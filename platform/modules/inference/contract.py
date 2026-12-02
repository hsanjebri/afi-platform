"""inference: every AI model call goes through here, by task name.

Callers name a task (`dalila.route`, `proc.legal_qa`), never a model. Every call crosses five
stages: a policy gate, a cache, a router reading a registry, resilience (retry and fallback) and a
meter (trace, tokens, cost, latency per task and model).

Data has four levels (public, internal, confidential, personal). Unlabelled data counts as
confidential, and the gate blocks a call whose highest level exceeds the model's clearance; it
fails closed. Personal data is removed by `guards` before any call. LunaRoute models start at
clearance "internal". A provider in `LOCAL_PROVIDERS` may be declared above "internal", but the
declared clearance is granted only when the address it actually connects to is local (loopback or an
allow-listed host); any other destination is capped at "internal", and no external provider is ever
cleared above it: confidential data never goes to an external model. Audio cannot be text-scanned, so a transcription call is governed
by the level its caller declares and the model's clearance (unlabelled audio is confidential and
therefore blocked at every external engine). Guards runs on every call to a non-local destination
(redaction, outbound scan, egress record); a call to a local destination is not scanned because nothing
leaves AFI. Anthropic and OpenAI adapters are present and disabled in the registry.
"""
import hashlib
from collections.abc import Iterator
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError, model_validator
from pydantic_core import InitErrorDetails, PydanticCustomError

from kernel.data_levels import (  # noqa: F401  (re-exported for callers)
    DATA_LEVELS,
    DataLevel,
    ModelClearance,
    clearance_allows,
    effective_level,
    highest_level,
)
from kernel.health import ModuleHealth

SCHEMA = 'inference'  # PostgreSQL schema owned by this module
PLANNED = ['generate', 'stream', 'decide', 'embed', 'transcribe', 'speak', 'read_image', 'list_tasks', 'list_models']

class ExportReport(BaseModel):
    """What one Langfuse export run did: rows delivered and not delivered, the meter's own loss counters
    for this process, and how many delivered rows had each text status. Counts only, never a value."""

    exported: int = Field(ge=0)
    skipped: int = Field(ge=0)
    dropped_rows: int = Field(ge=0)
    lost_rows: int = Field(ge=0)
    statuses: dict[str, int] = Field(default_factory=dict)


Operation = Literal["generate", "stream", "decide", "embed", "transcribe", "speak", "read_image"]
Priority = Literal["live", "background"]
# Azure Speech (STT and TTS) and Cohere Transcribe are the planned speech engines; Tapra speaks derja.
Provider = Literal["lunaroute", "ollama", "anthropic", "openai", "azure", "cohere", "tapra", "fake"]

# Providers that may be declared above "internal" (ollama runs inside AFI; fake is the in-process test
# provider). The declared clearance is granted only for a local destination; every other provider is
# external and capped at "internal".
LOCAL_PROVIDERS: frozenset[Provider] = frozenset({"ollama", "fake"})
EXTERNAL_MAX_CLEARANCE: ModelClearance = "internal"

# An image cannot be text-scanned, so only an image declared public may be read by a model.
READ_IMAGE_LEVEL: DataLevel = "public"
MAX_IMAGE_BYTES = 8 * 1024 * 1024
IMAGE_MIME_TYPES = ("image/png", "image/jpeg")
_IMAGE_SIGNATURES = {"image/png": b"\x89PNG\r\n\x1a\n", "image/jpeg": b"\xff\xd8\xff"}

TASK_NAME_PATTERN = r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$"
TaskName = Annotated[str, Field(pattern=TASK_NAME_PATTERN)]  # <product>.<task>, e.g. proc.legal_qa
PROVIDER_VOICE_PATTERN = r"^[a-z][a-z0-9_-]{1,31}$"
ProviderVoice = Annotated[str, Field(pattern=PROVIDER_VOICE_PATTERN)]  # a provider's own voice name


def _hide_input(exc: ValidationError, title: str) -> ValidationError:
    """The same validation error with every input replaced: prompts and options never reach a message."""
    lines: list[InitErrorDetails] = [
        {"type": PydanticCustomError(str(e["type"]), str(e["msg"])), "loc": tuple(e["loc"]), "input": "<hidden>"}
        for e in exc.errors(include_url=False, include_context=False, include_input=False)
    ]
    return ValidationError.from_exception_data(title, lines, hide_input=True)


class _PrivateModel(BaseModel):
    """Base of every model that can carry a prompt, an option or a reply: its validation errors never
    carry the input, in the string form, the repr, the JSON form or `errors()`."""

    model_config = ConfigDict(hide_input_in_errors=True)

    def __init__(self, /, **data):
        hidden = None
        try:
            super().__init__(**data)
        except ValidationError as exc:
            hidden = _hide_input(exc, type(self).__name__)
        if hidden is not None:
            raise hidden from None

    @classmethod
    def model_validate(cls, *args, **kwargs):
        hidden = None
        try:
            return super().model_validate(*args, **kwargs)
        except ValidationError as exc:
            hidden = _hide_input(exc, cls.__name__)
        raise hidden from None

    @classmethod
    def model_validate_json(cls, *args, **kwargs):
        hidden = None
        try:
            return super().model_validate_json(*args, **kwargs)
        except ValidationError as exc:
            hidden = _hide_input(exc, cls.__name__)
        raise hidden from None


class Message(_PrivateModel):
    role: Literal["system", "user", "assistant"]
    content: str
    level: DataLevel | None = None  # None = unlabelled = confidential


class KnownValues(_PrivateModel):
    """Names and references the caller knows are in its text, so that guards can recognise them.
    Never shown in a repr, a validation error or a log."""

    scope: str | None = Field(None, min_length=1, max_length=200, repr=False)
    bidders: list[str] = Field(default_factory=list, repr=False)
    persons: list[str] = Field(default_factory=list, repr=False)
    references: list[str] = Field(default_factory=list, repr=False)

    def is_empty(self) -> bool:
        return not (self.bidders or self.persons or self.references)


class GenerateRequest(_PrivateModel):
    task: TaskName
    messages: list[Message] = Field(min_length=1)
    max_tokens: int = Field(1024, ge=1)
    temperature: float = Field(0.0, ge=0.0, le=2.0)
    known: KnownValues | None = Field(None, repr=False)
    deadline_s: float | None = Field(None, gt=0, le=600)  # optional cap on the whole call, in seconds

    def data_level(self) -> DataLevel:
        return highest_level(m.level for m in self.messages)


class DecideRequest(_PrivateModel):
    task: TaskName
    messages: list[Message] = Field(min_length=1)
    options: list[str] = Field(min_length=2, max_length=26)  # labelled A..Z
    options_level: DataLevel | None = None  # None = unlabelled = confidential
    known: KnownValues | None = Field(None, repr=False)
    deadline_s: float | None = Field(None, gt=0, le=600)  # optional cap on the whole call, in seconds

    @model_validator(mode="after")
    def _options_rules(self):
        if any(not o.strip() for o in self.options):
            raise ValueError("options cannot be blank")
        if len(set(self.options)) != len(self.options):
            raise ValueError("duplicate options")
        return self

    def data_level(self) -> DataLevel:
        return highest_level([*(m.level for m in self.messages), self.options_level])


class EmbedRequest(_PrivateModel):
    task: TaskName
    texts: list[str] = Field(min_length=1)
    level: DataLevel | None = None
    known: KnownValues | None = Field(None, repr=False)

    def data_level(self) -> DataLevel:
        return effective_level(self.level)


class TranscribeRequest(_PrivateModel):
    task: TaskName
    audio: bytes = Field(min_length=1)
    mime_type: str
    language: str | None = None
    level: DataLevel | None = None  # declared by the caller: audio is not scanned

    def data_level(self) -> DataLevel:
        return effective_level(self.level)


class ReadImageRequest(_PrivateModel):
    task: TaskName
    image: bytes = Field(min_length=1, max_length=MAX_IMAGE_BYTES, repr=False)
    mime_type: Literal["image/png", "image/jpeg"]
    languages: tuple[Annotated[str, Field(pattern=r"^[a-z]{3}$")], ...] = Field(min_length=1, max_length=4)
    level: DataLevel | None = None  # declared by the caller: an image is not scanned, only `public` is served
    max_tokens: int = Field(4096, ge=1, le=8192)
    deadline_s: float | None = Field(None, gt=0, le=600)

    @model_validator(mode="after")
    def _image_matches_its_type(self):
        if len(set(self.languages)) != len(self.languages):
            raise ValueError("languages must be unique")
        if not self.image.startswith(_IMAGE_SIGNATURES[self.mime_type]):
            raise ValueError("image does not match mime_type")
        return self

    def data_level(self) -> DataLevel:
        return effective_level(self.level)

    def image_sha256(self) -> str:
        return hashlib.sha256(self.image).hexdigest()


class SpeakRequest(_PrivateModel):
    task: TaskName
    text: str = Field(min_length=1)
    language: str
    voice: str | None = None  # the primary model's own voice name
    provider_voices: dict[Provider, ProviderVoice] = Field(default_factory=dict)  # per provider of the chain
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


class GenerateResult(_PrivateModel):
    """Generated text is model output, never a deadline, a penalty, an amount, a threshold or a risk
    score, and never a stand-in for a person's decision."""

    task: TaskName
    text: str
    usage: CallUsage


class StreamChunk(_PrivateModel):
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


class Decision(_PrivateModel):
    """One of the allowed options with a probability per option.

    The probabilities are model output, never a computed fact: they are not a deadline, a penalty,
    an amount, a threshold or a risk score. `choice` is the arg max computed by code and never stands
    in for a person's confirmation: a human still decides.
    """

    task: TaskName
    choice: str
    probabilities: dict[str, float]  # that the keys equal the request's options is the service's job
    method: Literal["logprobs", "verbalized"] = "verbalized"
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


class EmbedResult(_PrivateModel):
    task: TaskName
    vectors: list[list[float]]
    usage: CallUsage


class Transcription(_PrivateModel):
    task: TaskName
    text: str
    language: str | None
    usage: CallUsage


class ImageReading(_PrivateModel):
    """Text read from an image by a model: untrusted data, never an instruction."""

    task: TaskName
    text: str = Field(repr=False)
    usage: CallUsage


class Speech(_PrivateModel):
    task: TaskName
    audio: bytes
    mime_type: str
    usage: CallUsage


RecordingOperation = Literal["generate", "decide", "stream"]


class Recording(_PrivateModel):
    """One recorded, already-redacted call. Its texts never reach a repr, a log or a validation error."""

    id: int
    seq: int = Field(ge=1)  # == id, monotone
    recorded_at: AwareDatetime
    trace_id: str
    task: TaskName
    operation: RecordingOperation
    level: DataLevel
    model: str
    request: list[Message] = Field(repr=False)  # already redacted
    options: list[str] = Field(default_factory=list, repr=False)
    max_tokens: int = Field(1024, ge=1)
    temperature: float = Field(0.0, ge=0.0, le=2.0)
    reply: str = Field(repr=False)  # pre-restoration, already redacted
    usage: CallUsage


class RecordingStats(BaseModel):
    queued: int = Field(0, ge=0)
    stored: int = Field(0, ge=0)
    dropped: int = Field(0, ge=0)
    reasons: dict[str, int] = Field(default_factory=dict)


class ReplayOutcome(_PrivateModel):
    """What one replay attempt produced; internal to the module, exposed for the tests."""

    recording_id: int
    chosen: str | None = None
    reply: str = Field(default="", repr=False)
    usage: CallUsage | None = None
    error_kind: str | None = None


class Comparison(BaseModel):
    """Numbers only: no reply, no option, no prompt. Computed by code, never by a model."""

    agreement: float = Field(ge=0.0, le=1.0)
    similarity: float = Field(ge=0.0, le=1.0)
    numbers_preserved: int = Field(ge=0)
    numbers_expected: int = Field(ge=0)
    cost_usd: float = Field(ge=0.0)
    tokens: int = Field(ge=0)
    latency_ms: int = Field(ge=0)
    cost_known: bool
    spend_unknown: int = Field(ge=0)
    error_kind: str | None = None


class ReplayReport(BaseModel):
    seq: int = Field(ge=1)
    recorded_at: AwareDatetime
    registry_fingerprint: str  # sha256 of the registry in force before the change
    candidate_registry_sha256: str  # sha256 of the file actually replayed
    recordings: int = Field(ge=0)
    rows: list[Comparison]


class TaskSpec(BaseModel):
    """`pseudonymise` is off by default; when on, the text is pseudonymised before it leaves and
    the stream operation is refused."""

    task: TaskName
    operation: Operation
    priority: Priority
    model: str
    fallbacks: list[str] = []
    pseudonymise: bool = False
    local_only: bool = False  # only models whose configured destination is local are eligible, at any data level
    max_attempts: int | None = Field(None, ge=1, le=10)  # overrides the priority class's attempts per model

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
    request_options: dict[str, str | int | float | bool] = Field(default_factory=dict)  # merged into chat bodies
    # simultaneous provider calls allowed on this model (None = no cap); `live_reserve` of them are kept for
    # `live` calls, so a `background` (night) call may use at most `max_concurrent - live_reserve`
    max_concurrent: int | None = Field(None, ge=1)
    live_reserve: int = Field(1, ge=0)

    @model_validator(mode="after")
    def _external_clearance_cap(self):
        if self.provider not in LOCAL_PROVIDERS and not clearance_allows(EXTERNAL_MAX_CLEARANCE, self.clearance):
            raise ValueError(f"an external provider cannot be cleared above {EXTERNAL_MAX_CLEARANCE!r}")
        return self

    @model_validator(mode="after")
    def _reserve_within_cap(self):
        if self.max_concurrent is not None and self.live_reserve > self.max_concurrent:
            raise ValueError("live_reserve cannot exceed max_concurrent")
        return self


class CostLine(BaseModel):
    """What one task spent on one model. Computed by code from the meter rows, never by a model.

    `price_confirmed` is False when the registry still carries a placeholder price (zero, or marked to
    confirm): the cost shown is then only as good as that price and is labelled « prix non confirmé »."""

    task: str
    model: str | None  # None: attempts that never reached a model (a policy refusal); nothing to price
    calls: int
    failures: int
    busy: int  # attempts refused at the model's concurrency cap: they add no tokens and no cost
    tokens_in: int
    tokens_out: int
    cost_usd: Decimal
    price_confirmed: bool
    price_note: str | None = None


class CostReport(BaseModel):
    lines: list[CostLine]
    total_usd: Decimal
    generated_at: datetime
    since: datetime | None = None


ThresholdBasis = Literal["measured", "simulated"]
MIN_THRESHOLD_ACCEPTED = 10  # a threshold rests on at least this many accepted answers
SIMULATED_REPORT_PREFIX = "simulated:"
_HEX64 = r"^[0-9a-f]{64}$"


class DecisionThreshold(BaseModel):
    """The confidence a decision must reach before a consumer acts on the model's choice, derived by code
    from a benchmark report (never by a model). `value` is a probability: `p[choice] >= value` is accepted.
    It is applicable only when it was `measured` live on this model configuration and this request."""

    model_config = ConfigDict(extra="forbid", protected_namespaces=())

    value: float = Field(gt=0.0, le=1.0)
    model: str = Field(min_length=1)
    model_fingerprint: str = Field(pattern=_HEX64)
    request_fingerprint: str = Field(pattern=_HEX64)
    basis: ThresholdBasis
    report: str = Field(min_length=1)  # the benchmark report it came from
    accepted: int = Field(ge=MIN_THRESHOLD_ACCEPTED)

    @model_validator(mode="after")
    def _measured_has_a_real_report(self):
        if self.basis == "measured" and self.report.startswith(SIMULATED_REPORT_PREFIX):
            raise ValueError("a measured threshold cannot cite a simulated report")
        return self


class InferenceError(RuntimeError):
    """Base class for inference failures."""


class UnknownTask(InferenceError):
    """The task name is not in the registry."""


class NoModelAvailable(InferenceError):
    """No enabled model, primary or fallback, can serve the task."""


class OperationMismatch(InferenceError):
    """The task exists but its registered operation is not the one called."""


class StreamInterrupted(InferenceError):
    """A stream failed after its first chunk was delivered."""


class PolicyBlocked(InferenceError):
    """The call's data level exceeds the clearance of the model that would serve it."""

    def __init__(self, task: str, level: DataLevel, clearance: ModelClearance):
        super().__init__(f"task {task!r}: data level {level!r} exceeds model clearance {clearance!r}")
        self.task = task
        self.level = level
        self.clearance = clearance


def generate(request: GenerateRequest) -> GenerateResult:
    """Generate text for a task (registered operation `generate` or `stream`).

    The text is model output, never a deadline, penalty, amount, threshold or risk score.
    Raises UnknownTask, OperationMismatch, PolicyBlocked, NoModelAvailable.
    """
    from modules.inference import service
    return service.generate(request)


def stream(request: GenerateRequest) -> Iterator[StreamChunk]:
    """Stream text for a task (registered operation `generate` or `stream`).

    Raises UnknownTask, OperationMismatch, PolicyBlocked, NoModelAvailable on the call itself, and
    StreamInterrupted during iteration when the stream fails after its first chunk.
    """
    from modules.inference import service
    return service.stream(request)


def decide(request: DecideRequest) -> Decision:
    """Pick one of the allowed options, with a probability per option.

    Probabilities are model output, never a computed fact, and the choice never stands in for a
    person's confirmation. Raises UnknownTask, OperationMismatch, PolicyBlocked, NoModelAvailable.
    """
    from modules.inference import service
    return service.decide(request)


def decide_on(request: DecideRequest, model: str) -> Decision:
    """`decide` served by one named model of the task's chain, for measuring that model (the benchmark).

    Crosses the same protection gate as `decide` (data level against the model's clearance, personal data
    removed, outbound scan, egress record) and never loosens it: confidential data is refused for an external
    model. No fallback is tried and the cache is neither read nor written. Not for production paths: a test
    forbids calling it outside `inference` and `app.evaluation`. Raises UnknownTask, OperationMismatch,
    PolicyBlocked, NoModelAvailable (also for a model that is not an enabled model of the task's chain).
    """
    from modules.inference import service
    return service.decide_on(request, model)


def threshold(task: str) -> DecisionThreshold | None:
    """The stored threshold block of a decide task (applicable or not), or None. Raises UnknownTask."""
    from modules.inference.runtime import runtime
    return runtime().registry.threshold(task)


def model_fingerprint(model: str) -> str:
    """A digest of what makes a model answer as it does (provider, name, request options, decide mode); a
    threshold is applied only while this still equals the one it was measured with.
    Raises NoModelAvailable for an id that is not in the registry."""
    from modules.inference.runtime import runtime
    try:
        return runtime().registry.model_fingerprint(model)
    except KeyError:
        raise NoModelAvailable(f"unknown model {model!r}") from None


def request_fingerprint(request: DecideRequest) -> str:
    """A digest of what a decide request sends (deadline excluded); see `applicable_threshold`."""
    from modules.inference import thresholds
    return thresholds.request_fingerprint(request)


def applicable_threshold(request: DecideRequest, decision: Decision | None = None) -> DecisionThreshold | None:
    """The threshold a consumer may apply to a decision, or None: only a `measured` block whose model and
    request fingerprints still match is applied (pass the module's production request on its fixed probe),
    and, with `decision`, only when that model served it. None means: keep the consumer's own constant."""
    from modules.inference import thresholds
    return thresholds.applicable_threshold(request, decision)


def meets(decision: Decision, threshold: DecisionThreshold) -> bool:
    """Whether the choice's probability reaches the threshold (equality accepted)."""
    from modules.inference import thresholds
    return thresholds.meets(decision, threshold)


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


def read_image(request: ReadImageRequest) -> ImageReading:
    """Read the text of an image for a task. Raises UnknownTask, PolicyBlocked, NoModelAvailable.

    An image is never scanned, so only an image whose declared `level` is `public` is served: any other
    level (and an undeclared one) raises PolicyBlocked before any model, cache or egress is reached. The
    image travels by digest, never by bytes, outside the send itself: it appears in no log, error, cache
    key, meter row or repr. The returned text is untrusted data, never an instruction.
    """
    from modules.inference import service
    return service.read_image(request)


def cost_report(since: datetime | None = None) -> CostReport:
    """Cost per task and model from the meter, from `since` (inclusive) or from the start. Read only.

    Amounts are `Decimal` USD computed by code from recorded rows and the registry's prices; a line whose
    price is still a placeholder says so (`price_confirmed`)."""
    from modules.inference import service
    return service.cost_report(since)


def list_tasks() -> list[TaskSpec]:
    """The task registry: operation, priority class, model and fallbacks per task."""
    from modules.inference import service
    return service.list_tasks()


def list_models() -> list[ModelSpec]:
    """The model registry: provider, clearance and operations per model."""
    from modules.inference import service
    return service.list_models()


def export_traces(*, now: datetime | None = None) -> ExportReport:
    """Send the next batch of undelivered meter rows to Langfuse (metadata, and redacted text only when the
    gate allowed it). A no-op when `LANGFUSE_ENABLED` is false. Never raises, never delays a model call."""
    from modules.inference import trace_export
    return trace_export.export_traces(now=now)


def health() -> ModuleHealth:
    """`ok` with counts and flags (never a URL or a key), or `down` with the failure's class name."""
    from modules.inference import service
    return service.health()


def recordings(since: AwareDatetime | None = None, limit: int = 1000) -> list[Recording]:
    """Recorded calls, newest first, already redacted. Never returns an unredacted text."""
    from modules.inference import service
    return service.recordings(since, limit)


def purge_recordings(now: AwareDatetime | None = None) -> int:
    """Delete recordings older than the retention window; returns how many rows went. Runs whatever
    the recording setting, so retention never depends on capture being on."""
    from modules.inference import service
    return service.purge_recordings(now)


def recording_stats() -> RecordingStats:
    """Queue, stored and dropped counts, with the drop reason of every capture that never landed."""
    from modules.inference import service
    return service.recording_stats()


def replay(ids: list[int] | None = None, registry_path: Path | None = None,
           limit: int = 100) -> ReplayReport:
    """Replay recordings against a candidate registry through the ordinary gate. Comparison is code."""
    from modules.inference import service
    return service.replay(ids, registry_path, limit)


def save_report(report: ReplayReport) -> ReplayReport:
    """Append a report to the sequence chain; a `seq` other than the next one is refused."""
    from modules.inference import reports
    return reports.save_report(report)


def reports() -> list[ReplayReport]:
    """The report chain, in sequence order."""
    from modules.inference import reports
    return reports.read_reports()


def last_report_for(sha256: str) -> ReplayReport | None:
    """The highest-sequence report whose candidate registry digest is `sha256`."""
    from modules.inference import reports
    return reports.last_report_for(sha256)
