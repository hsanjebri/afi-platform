"""The policy gate: stage one of every call. Pure computation, no I/O.

Order of checks: unknown task, operation mismatch, stream on a pseudonymising task, the request's level
(an image is refused at any level but `public`, whatever the models), then the eligible chain:
the task's models that are enabled, support the operation, sit at a local destination when the task is
local-only, and whose effective clearance (declared
clearance capped by the locality of the configured host) admits the level. An unlabelled input
counts as confidential and `personal` is refused by every clearance. The gate reads only the
runtime's in-memory registry and settings: it resolves no name, opens no socket and touches no cache.
"""
from dataclasses import dataclass, replace
from typing import Protocol

from kernel.data_levels import DATA_LEVELS, DataLevel, ModelClearance, clearance_allows
from modules.inference.contract import READ_IMAGE_LEVEL, NoModelAvailable, OperationMismatch, PolicyBlocked
from modules.inference.locality import destination_is_local, effective_clearance
from modules.inference.registry import ModelEntry
from modules.inference.runtime import Runtime

_GENERATE_LIKE = frozenset({"generate", "stream"})


class _Request(Protocol):
    task: str

    def data_level(self) -> DataLevel: ...


@dataclass(frozen=True)
class GateResult:
    task: str
    level: DataLevel
    eligible: list[ModelEntry]  # in chain order: the primary first, then the fallbacks
    require_local: bool  # the destination must be local when the level is above internal


def _effective(rt: Runtime, entry: ModelEntry) -> ModelClearance:
    return effective_clearance(
        entry.clearance, entry.provider, rt.base_urls.get(entry.provider), rt.settings.local_host_names
    )


def gate(rt: Runtime, request: _Request, operation: str) -> GateResult:
    spec = rt.registry.task(request.task)  # UnknownTask
    allowed = _GENERATE_LIKE if operation in _GENERATE_LIKE else frozenset({operation})
    if spec.operation not in allowed:
        raise OperationMismatch(f"task {request.task!r} is registered for {spec.operation!r}, not {operation!r}")
    if operation == "stream" and spec.pseudonymise:
        raise OperationMismatch(f"task {request.task!r} pseudonymises its text and cannot stream")
    level = request.data_level()
    if operation == "read_image" and level != READ_IMAGE_LEVEL:  # an image is never scanned: only public is served
        raise PolicyBlocked(request.task, level, READ_IMAGE_LEVEL)
    candidates = [m for m in rt.registry.chain(request.task) if m.spec.enabled and operation in m.spec.operations]
    if not candidates:
        raise NoModelAvailable(f"task {request.task!r}: no enabled model for {operation!r}")
    if spec.local_only:
        candidates = [m for m in candidates if destination_is_local(
            m.spec.provider, rt.base_urls.get(m.provider), rt.settings.local_host_names)]
        if not candidates:
            raise NoModelAvailable(f"task {request.task!r} is local-only and no local destination is configured")
    eligible = [m for m in candidates if clearance_allows(_effective(rt, m), level)]
    if not eligible:
        highest = max((_effective(rt, m) for m in candidates), key=DATA_LEVELS.index)
        raise PolicyBlocked(request.task, level, highest)
    return GateResult(request.task, level, eligible, spec.local_only or level not in ("public", "internal"))


def only_model(rt: Runtime, gated: GateResult, request: _Request, model_id: str) -> GateResult:
    """The gate's result narrowed to one named model of the task's chain, for a call that must be served by
    that model alone. The model passes the same checks as in `gate`: a model outside the chain or disabled
    is `NoModelAvailable`; one whose effective clearance is below the data level is `PolicyBlocked`."""
    chain = {m.id: m for m in rt.registry.chain(request.task)}
    entry = chain.get(model_id)
    if entry is None or not entry.spec.enabled:
        raise NoModelAvailable(f"task {request.task!r}: model {model_id!r} is not an enabled model of its chain")
    match = [m for m in gated.eligible if m.id == model_id]
    if not match:
        raise PolicyBlocked(request.task, gated.level, _effective(rt, entry))
    return replace(gated, eligible=match)
