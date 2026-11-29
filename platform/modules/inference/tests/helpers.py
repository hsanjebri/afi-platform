"""Builders for registry files in tests. Obviously fake values only."""
from pathlib import Path

import yaml


def write_registry(tmp_path: Path, models: list[dict], tasks: list[dict], *, version: int = 1,
                   thresholds: dict | None = None) -> Path:
    path = Path(tmp_path) / "registry.yaml"
    data = {"version": version, "models": models, "tasks": tasks}
    if thresholds is not None:
        data["thresholds"] = thresholds
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def fake_model(id, name=None, clearance="confidential", operations=("generate", "stream", "decide", "embed"),
               decide_mode="logprobs", dimensions=8, **extra) -> dict:
    return {"id": id, "provider": "fake", "name": name or id, "clearance": clearance,
            "operations": list(operations), "decide_mode": decide_mode, "dimensions": dimensions, **extra}


def http_model(id, provider="lunaroute", name=None, clearance="internal", **extra) -> dict:
    return {"id": id, "provider": provider, "name": name or id, "clearance": clearance,
            "operations": ["generate", "stream", "decide"], "decide_mode": "logprobs", **extra}
