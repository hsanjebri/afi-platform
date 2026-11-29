"""Shared fixtures for the limiter tests: a model entry with a cap. Fake values only."""
from modules.inference.contract import ModelSpec
from modules.inference.registry import ModelEntry


def capped(model_id: str = "fake.a", cap: int | None = 3, reserve: int = 1) -> ModelEntry:
    spec = ModelSpec(id=model_id, provider="fake", name=model_id, clearance="internal", operations=["generate"],
                     max_concurrent=cap, live_reserve=reserve)
    return ModelEntry(spec=spec)


class ScriptedStore:
    """A lease store in a dict, with switches to make it fail or stall. No grace logic: the real Lua is
    exercised against Redis in test_limiter_redis.py."""

    def __init__(self) -> None:
        import threading

        self.leases: dict[str, tuple[str, str]] = {}
        self.fail = False
        self.stall: threading.Event | None = None  # while set up and not released, every call hangs on it
        self.acquires = 0
        self.releases = 0

    def _gate(self) -> None:
        if self.stall is not None:
            self.stall.wait(5)
        if self.fail:
            raise ConnectionError("store down")

    def acquire(self, model_id, priority, limit, token, hold_s, grace_s) -> bool:
        self.acquires += 1
        self._gate()
        if sum(1 for m, _ in self.leases.values() if m == model_id) >= limit:
            return False
        self.leases[token] = (model_id, priority)
        return True

    def release(self, model_id, priority, token) -> None:
        self.releases += 1
        self._gate()
        self.leases.pop(token, None)
