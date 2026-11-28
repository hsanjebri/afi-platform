"""The concept decision task is declared in the inference registry and reaches only local models."""
from pathlib import Path

import yaml

from modules.inference import contract as inference
from modules.inference.contract import LOCAL_PROVIDERS
from modules.retrieval import contract as retrieval

_TASK = "dalila.concept_decide"


def _shipped() -> dict:
    return yaml.safe_load(Path(inference.__file__).with_name("registry.yaml").read_text(encoding="utf-8"))


def test_concept_decide_task_is_local_only():
    data = _shipped()
    models = {m["id"]: m for m in data["models"]}
    task = next((t for t in data["tasks"] if t["task"] == _TASK), None)
    assert task is not None
    assert task["operation"] == "decide"
    assert task["model"].startswith("ollama.")
    assert task.get("fallbacks") == []
    for model_id in [task["model"], *task.get("fallbacks", [])]:
        assert model_id.startswith("ollama.")
        assert models[model_id]["provider"] in LOCAL_PROVIDERS
        assert models[model_id]["clearance"] == "confidential"
    by_name = {t.task: t for t in inference.list_tasks()}
    assert by_name[_TASK].operation == "decide" and by_name[_TASK].fallbacks == []


def test_concept_embedding_goes_through_retrieval_embed():
    assert retrieval.EMBED_TASK == "retrieval.embed"
    tasks = {t.task: t for t in inference.list_tasks()}
    models = {m.id: m for m in inference.list_models()}
    assert models[tasks[retrieval.EMBED_TASK].model].provider in LOCAL_PROVIDERS
