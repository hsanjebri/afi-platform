"""Shared fixtures for the limiter tests: a model entry with a cap. Fake values only."""
from modules.inference.contract import ModelSpec
from modules.inference.registry import ModelEntry


def capped(model_id: str = "fake.a", cap: int | None = 3, reserve: int = 1) -> ModelEntry:
    spec = ModelSpec(id=model_id, provider="fake", name=model_id, clearance="internal", operations=["generate"],
                     max_concurrent=cap, live_reserve=reserve)
    return ModelEntry(spec=spec)
