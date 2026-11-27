"""Deterministic embedders and model lists for retrieval tests, typed against the inference contract."""
import hashlib
import math
import re
from collections.abc import Callable, Mapping, Sequence

from modules.inference.contract import CallUsage, EmbedRequest, EmbedResult, ModelSpec


def _bucket(token: str, dims: int) -> int:
    return int.from_bytes(hashlib.sha256(token.encode("utf-8")).digest()[:8], "big") % dims


def _normalise(counts: list[float]) -> list[float]:
    norm = math.sqrt(sum(c * c for c in counts))
    return [c / norm for c in counts]


def bow_vector(text: str, dims: int) -> list[float]:
    """Hashed bag of words, L2-normalised; a text with no token sets bucket 0 (never a zero vector)."""
    counts = [0.0] * dims
    tokens = re.findall(r"\w+", text.lower())
    for token in tokens:
        counts[_bucket(token, dims)] += 1.0
    if not tokens:
        counts[0] = 1.0
    return _normalise(counts)


def concept_vector(text: str, dims: int, concepts: Mapping[str, str]) -> list[float]:
    """Like `bow_vector`, but words mapped by `concepts` share one bucket, so different words can be neighbours."""
    counts = [0.0] * dims
    tokens = re.findall(r"\w+", text.lower())
    for token in tokens:
        counts[_bucket(concepts.get(token, token), dims)] += 1.0
    if not tokens:
        counts[0] = 1.0
    return _normalise(counts)


class FakeEmbedder:
    """Callable `EmbedRequest -> EmbedResult` that records every request."""

    def __init__(self, model_id: str = "fake.bow", dims: int = 64,
                 vector: Callable[[str, int], list[float]] = bow_vector):
        self.model_id = model_id
        self.dims = dims
        self.vector = vector
        self.requests: list[EmbedRequest] = []
        self.on_call: Callable[[EmbedRequest], None] | None = None

    @property
    def calls(self) -> int:
        return len(self.requests)

    def __call__(self, request: EmbedRequest) -> EmbedResult:
        self.requests.append(request)
        if self.on_call is not None:
            self.on_call(request)
        return self.result(request, [self.vector(t, self.dims) for t in request.texts])

    def result(self, request: EmbedRequest, vectors: Sequence[Sequence[float]], model_id: str | None = None):
        usage = CallUsage(provider="fake", model=model_id or self.model_id, latency_ms=0, trace_id="t")
        return EmbedResult(task=request.task, vectors=[list(v) for v in vectors], usage=usage)


def fake_models(model_id: str = "fake.bow", name: str = "bow-v1") -> list[ModelSpec]:
    return [ModelSpec(id=model_id, provider="fake", name=name, clearance="confidential", operations=["embed"])]
