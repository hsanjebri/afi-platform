"""Decision thresholds in use: fingerprints, applicability and the one boundary comparison.

A threshold block lives in the registry and is derived by code from a benchmark report. It is applied only
when it was `measured` (never `simulated`), on the model that served the decision, with the very model
configuration and request the benchmark used; any change to either makes the block stale and it is ignored,
so a consumer falls back to its own provisional constant instead of trusting a number nobody measured.

`request_fingerprint` is taken on a module's production request built from its fixed probe (the module's
`build_decide_request`), not on a live visitor request: it changes when the prompt, the options or their data
levels change. The deadline is not part of it.
"""
import hashlib
import json

from modules.inference.contract import DecideRequest, Decision, DecisionThreshold, UnknownTask
from modules.inference.runtime import runtime


def request_fingerprint(request: DecideRequest) -> str:
    """sha256 over the task, messages (role, content, level), options, option level and known values."""
    payload = {
        "task": request.task,
        "messages": [[m.role, m.content, m.level] for m in request.messages],
        "options": list(request.options),
        "options_level": request.options_level,
        "known": request.known.model_dump(mode="json") if request.known is not None else None,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def applicable_threshold(request: DecideRequest, decision: Decision | None = None) -> DecisionThreshold | None:
    """The stored threshold of the request's task when it may be applied now, else None.

    Applicable means: basis `measured`, the model fingerprint equals the current one, the request
    fingerprint equals the current one, and, when `decision` is given, the decision was served by the model
    the threshold was measured on (a fallback answer was never measured)."""
    rt = runtime()
    try:
        stored = rt.registry.threshold(request.task)
    except UnknownTask:
        return None  # no such task: nothing was measured, the consumer keeps its constant
    if stored is None or stored.basis != "measured":
        return None
    if stored.model_fingerprint != rt.registry.model_fingerprint(stored.model):
        return None
    if stored.request_fingerprint != request_fingerprint(request):
        return None
    if decision is not None and decision.usage.model != stored.model:
        return None
    return stored


def meets(decision: Decision, threshold: DecisionThreshold) -> bool:
    """True when the chosen option's probability reaches the threshold. Equality is accepted: this is the
    single place the boundary is decided."""
    return decision.probabilities[decision.choice] >= threshold.value
