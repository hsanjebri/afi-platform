"""The task and model registry: a YAML file read once, validated whole, failing closed.

A task changes model by editing the file only. Every defect raises `RegistryError`, which names the
model id, the task or the field concerned and never quotes the file's content (it could hold a secret).
The registry only declares a clearance: it is the contract that caps an external provider at
"internal", and the loader offers no way around that.
"""
import hashlib
import json
import re
from collections.abc import Iterable
from pathlib import Path
from typing import Literal

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    ValidationError,
    field_validator,
)

from modules.inference.contract import (
    DecisionThreshold,
    InferenceError,
    ModelClearance,
    ModelSpec,
    Operation,
    Provider,
    TaskSpec,
    UnknownTask,
)
from modules.guards.contract import EGRESS_MODEL_PATTERN, EGRESS_TASK_PATTERN

DEFAULT_ADAPTER_PROVIDERS: frozenset[str] = frozenset(
    {"lunaroute", "ollama", "anthropic", "openai", "azure", "cohere", "tapra", "fake"})
_CHAT: frozenset[Operation] = frozenset({"generate", "stream", "decide"})
# what each provider's adapter can serve: a model that lists anything else is refused at load, so no call
# can be routed to a capability the provider does not have (Anthropic has no embeddings and no audio)
PROVIDER_OPERATIONS: dict[Provider, frozenset[Operation]] = {
    "lunaroute": _CHAT | {"embed", "read_image"},
    "ollama": _CHAT | {"embed", "read_image"},
    "fake": _CHAT | {"embed", "read_image"},
    "anthropic": _CHAT,
    "openai": _CHAT | {"embed", "transcribe", "speak"},
    "azure": frozenset({"transcribe", "speak"}),
    "cohere": frozenset({"transcribe"}),
    "tapra": frozenset({"speak"}),
}
# providers that may read an image: derived from the map above so the two can never disagree
VISION_PROVIDERS: frozenset[str] = frozenset(p for p, ops in PROVIDER_OPERATIONS.items() if "read_image" in ops)
REGISTRY_FILE = Path(__file__).with_name("registry.yaml")  # the shipped registry
_TOP_KEYS = {"version", "models", "tasks", "thresholds"}
_EGRESS_MODEL = re.compile(EGRESS_MODEL_PATTERN)
_EGRESS_TASK = re.compile(EGRESS_TASK_PATTERN)
# request options a model may add to its chat bodies: a small allow-list, scalar values only
ALLOWED_REQUEST_OPTIONS: frozenset[str] = frozenset({"reasoning_effort"})
_DIGIT_RUN = re.compile(r"[0-9]{5,}")  # the egress record refuses such a run in a model id


class RegistryError(InferenceError):
    """The registry file is missing or malformed. The message names the defect, never the content."""


class ModelEntry(BaseModel, extra="forbid"):
    spec: ModelSpec
    decide_mode: Literal["logprobs", "verbalized"] | None = None
    dimensions: int | None = Field(None, gt=0)
    price_in_per_mtok: float = Field(0.0, ge=0.0)  # USD per million tokens
    price_out_per_mtok: float = Field(0.0, ge=0.0)
    to_confirm: bool = True

    @property
    def id(self) -> str:
        return self.spec.id

    @property
    def provider(self) -> Provider:
        return self.spec.provider

    @property
    def name(self) -> str:
        return self.spec.name

    @property
    def request_options(self) -> dict[str, str | int | float | bool]:
        return self.spec.request_options

    @property
    def clearance(self):
        return self.spec.clearance

    @property
    def max_concurrent(self) -> int | None:
        return self.spec.max_concurrent

    @property
    def live_reserve(self) -> int:
        return self.spec.live_reserve


class _RawModel(BaseModel, extra="forbid"):
    """A model line of the file: the contract's fields and the registry's extras side by side."""

    id: str
    provider: Provider
    name: str
    clearance: ModelClearance
    operations: list[Operation] = Field(min_length=1)
    enabled: bool = True
    decide_mode: Literal["logprobs", "verbalized"] | None = None
    dimensions: int | None = Field(None, gt=0)
    price_in_per_mtok: float = Field(0.0, ge=0.0)
    price_out_per_mtok: float = Field(0.0, ge=0.0)
    to_confirm: bool = True
    max_concurrent: int | None = Field(None, ge=1)
    live_reserve: int = Field(1, ge=0)
    request_options: dict[str, StrictStr | StrictInt | StrictFloat | StrictBool] = Field(default_factory=dict)

    @field_validator("request_options")
    @classmethod
    def _allowed_request_options(cls, value):
        unknown = sorted(set(value) - ALLOWED_REQUEST_OPTIONS)
        if unknown:
            raise ValueError(f"request option(s) {unknown} not allowed (allowed: {sorted(ALLOWED_REQUEST_OPTIONS)})")
        return value


class _RawTask(TaskSpec):
    model_config = ConfigDict(extra="forbid")


class _RawFile(BaseModel, extra="forbid"):
    version: int
    models: list[dict] = Field(min_length=1)
    tasks: list[dict] = Field(min_length=1)
    thresholds: dict[str, dict] = Field(default_factory=dict)  # task name -> DecisionThreshold block


def _describe(exc: ValidationError) -> str:
    """Field paths and error types only: the offending value is never repeated."""
    parts = []
    for e in exc.errors(include_url=False, include_context=False, include_input=False):
        where = ".".join(str(p) for p in e["loc"]) or "<root>"
        what = str(e["msg"]).removeprefix("Value error, ") if e["type"] == "value_error" else str(e["type"])
        parts.append(f"{where}: {what}")
    return "; ".join(parts)


class Registry:
    def __init__(self, tasks: dict[str, TaskSpec], models: dict[str, ModelEntry],
                 thresholds: dict[str, DecisionThreshold] | None = None):
        self._tasks = dict(tasks)
        self._models = dict(models)
        self._thresholds = dict(thresholds or {})

    def threshold(self, name: str) -> DecisionThreshold | None:
        """The stored threshold block of a decide task, or None. Whether it applies is `thresholds.applicable`."""
        self.task(name)  # UnknownTask
        return self._thresholds.get(name)

    def model_fingerprint(self, model_id: str) -> str:
        """Changes whenever what a model answers could change: its provider, name, options or decide mode.
        Prices, clearance and `enabled` are left out: they do not change an answer."""
        m = self._models[model_id]
        payload = {"id": m.id, "provider": m.provider, "name": m.name,
                   "request_options": dict(m.request_options), "decide_mode": m.decide_mode}
        return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    def task(self, name: str) -> TaskSpec:
        try:
            return self._tasks[name]
        except KeyError:
            raise UnknownTask(f"unknown task {name!r}") from None

    def chain(self, name: str) -> list[ModelEntry]:
        """The primary model then the fallbacks, in order (disabled ones included: the gate filters)."""
        spec = self.task(name)
        return [self._models[m] for m in (spec.model, *spec.fallbacks)]

    def model(self, model_id: str) -> ModelEntry | None:
        return self._models.get(model_id)

    def fingerprint(self, name: str) -> str:
        """Changes whenever the task or any model of its chain changes (cache keys depend on it)."""
        payload = {
            "task": self.task(name).model_dump(mode="json"),
            "chain": [m.model_dump(mode="json") for m in self.chain(name)],
        }
        blob = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(blob.encode()).hexdigest()

    def list_tasks(self) -> list[TaskSpec]:
        return [self._tasks[k] for k in sorted(self._tasks)]

    def list_models(self) -> list[ModelSpec]:
        return [self._models[k].spec for k in sorted(self._models)]


def load_registry(
    path: Path,
    *,
    allow_fake: bool,
    adapter_providers: Iterable[str] = DEFAULT_ADAPTER_PROVIDERS,
) -> Registry:
    path = Path(path)
    adapters = frozenset(adapter_providers)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        raise RegistryError(f"registry file {path.name!r} cannot be read") from None
    except UnicodeDecodeError:
        raise RegistryError(f"registry file {path.name!r} is not valid UTF-8") from None
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        line = f" near line {mark.line + 1}" if mark is not None else ""
        raise RegistryError(f"registry file {path.name!r} is not valid YAML{line}") from None
    if not isinstance(data, dict):
        raise RegistryError("registry: the top level must be a mapping")
    unknown = set(map(str, data)) - _TOP_KEYS
    if unknown:
        raise RegistryError(f"registry: unknown top-level field(s) {sorted(unknown)}")
    try:
        raw = _RawFile.model_validate(data)
    except ValidationError as exc:
        raise RegistryError(f"registry: {_describe(exc)}") from None
    if raw.version != 1:
        raise RegistryError("registry: unsupported version (expected 1)")

    models: dict[str, ModelEntry] = {}
    for item in raw.models:
        ident = item.get("id") if isinstance(item.get("id"), str) else "<no id>"
        try:
            m = _RawModel.model_validate(item)
            spec = ModelSpec(id=m.id, provider=m.provider, name=m.name, clearance=m.clearance,
                             operations=m.operations, enabled=m.enabled,
                             request_options=m.request_options, max_concurrent=m.max_concurrent,
                             live_reserve=m.live_reserve)
            entry = ModelEntry(spec=spec, decide_mode=m.decide_mode, dimensions=m.dimensions,
                               price_in_per_mtok=m.price_in_per_mtok,
                               price_out_per_mtok=m.price_out_per_mtok, to_confirm=m.to_confirm)
        except ValidationError as exc:
            raise RegistryError(f"model {ident!r}: {_describe(exc)}") from None
        if entry.id in models:
            raise RegistryError(f"duplicate model id {entry.id!r}")
        if "read_image" in entry.spec.operations:
            if entry.clearance != "public":
                raise RegistryError(f"model {entry.id!r}: a read_image model must be cleared 'public'")
            if entry.provider not in VISION_PROVIDERS:
                raise RegistryError(f"model {entry.id!r}: provider {entry.provider!r} cannot serve read_image")
        if entry.provider == "fake" and not allow_fake:
            raise RegistryError(f"model {entry.id!r}: provider 'fake' is not allowed (allow_fake is off)")
        for operation in entry.spec.operations:
            if operation not in PROVIDER_OPERATIONS[entry.provider]:
                raise RegistryError(
                    f"model {entry.id!r}: provider {entry.provider!r} does not support {operation!r}")
        if entry.spec.enabled and entry.provider not in adapters:
            raise RegistryError(f"model {entry.id!r}: enabled but provider {entry.provider!r} has no adapter")
        if entry.provider != "fake" and (not _EGRESS_MODEL.fullmatch(entry.id) or _DIGIT_RUN.search(entry.id)):
            raise RegistryError(f"model {entry.id!r}: the id cannot be recorded in the egress log")
        models[entry.id] = entry

    tasks: dict[str, TaskSpec] = {}
    for item in raw.tasks:
        ident = item.get("task") if isinstance(item.get("task"), str) else "<no task>"
        try:
            t = _RawTask.model_validate(item)
        except ValidationError as exc:
            raise RegistryError(f"task {ident!r}: {_describe(exc)}") from None
        if t.task in tasks:
            raise RegistryError(f"duplicate task {t.task!r}")
        if not _EGRESS_TASK.fullmatch(t.task):
            raise RegistryError(f"task {t.task!r}: the name cannot be recorded in the egress log")
        for model_id in (t.model, *t.fallbacks):
            if model_id not in models:
                raise RegistryError(f"task {t.task!r}: unknown model {model_id!r}")
            if t.operation not in models[model_id].spec.operations:
                raise RegistryError(f"task {t.task!r}: model {model_id!r} does not support {t.operation!r}")
        chain = [models[m] for m in (t.model, *t.fallbacks)]
        if t.operation == "read_image" and t.pseudonymise:
            raise RegistryError(f"task {t.task!r}: a read_image task cannot set pseudonymise")
        if t.operation == "decide":
            for m in chain:
                if m.decide_mode is None:
                    raise RegistryError(f"task {t.task!r}: model {m.id!r} has no decide_mode")
        if t.operation == "embed":
            dims = {m.dimensions for m in chain}
            if None in dims:
                raise RegistryError(f"task {t.task!r}: an embed model has no dimensions")
            if len(dims) > 1:
                raise RegistryError(f"task {t.task!r}: embed models disagree on dimensions")
        tasks[t.task] = TaskSpec(**t.model_dump())
    return Registry(tasks, models, _load_thresholds(raw.thresholds, tasks, models))


def _load_thresholds(blocks: dict[str, dict], tasks: dict[str, TaskSpec],
                     models: dict[str, ModelEntry]) -> dict[str, DecisionThreshold]:
    out: dict[str, DecisionThreshold] = {}
    for name, block in blocks.items():
        if name not in tasks:
            raise RegistryError(f"threshold {name!r}: unknown task")
        if tasks[name].operation != "decide":
            raise RegistryError(f"threshold {name!r}: only a decide task has a threshold")
        try:
            t = DecisionThreshold.model_validate(block)
        except ValidationError as exc:
            raise RegistryError(f"threshold {name!r}: {_describe(exc)}") from None
        if t.model not in (tasks[name].model, *tasks[name].fallbacks):
            raise RegistryError(f"threshold {name!r}: model {t.model!r} is not in the task's chain")
        if not models[t.model].spec.enabled:
            raise RegistryError(f"threshold {name!r}: model {t.model!r} is disabled")
        out[name] = t
    return out



