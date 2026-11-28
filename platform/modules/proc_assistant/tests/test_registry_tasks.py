"""The briefing tasks are declared in the inference registry and reach only local models."""
from pathlib import Path

import yaml

from modules.inference import contract as inference
from modules.inference.contract import LOCAL_PROVIDERS
from modules.proc_assistant.briefing import BIND_TASK, DRAFT_TASK, ROUTE_TASK, build_spec

_TASKS = {ROUTE_TASK: "decide", BIND_TASK: "decide", DRAFT_TASK: "generate"}
_SHIPPED_MODELS = ["lunaroute.chat", "lunaroute.embed", "ollama.chat", "ollama.bge-m3"]


def _shipped() -> dict:
    return yaml.safe_load(Path(inference.__file__).with_name("registry.yaml").read_text(encoding="utf-8"))


def test_briefing_tasks_registered():
    by_name = {t.task: t for t in inference.list_tasks()}
    for name, operation in _TASKS.items():
        spec = by_name[name]
        assert spec.operation == operation
        assert spec.priority == "live"
        assert spec.model == "ollama.chat"
        assert spec.fallbacks == []


def test_spec_names_the_registered_tasks():
    spec = build_spec("fr")
    assert {spec.route_task, spec.bind_task, spec.draft_task} == set(_TASKS)
    assert {t.task for t in inference.list_tasks()} >= set(_TASKS)


def test_briefing_tasks_reach_only_local_models():
    models = {m.id: m for m in inference.list_models()}
    declared = {m["id"]: m for m in _shipped()["models"]}
    spec = build_spec("fr")
    for name in (spec.route_task, spec.bind_task, spec.draft_task):
        task = next(t for t in inference.list_tasks() if t.task == name)
        chain = [task.model, *task.fallbacks]
        assert chain
        for model_id in chain:
            assert models[model_id].provider in LOCAL_PROVIDERS
            assert declared[model_id]["to_confirm"] is True


def test_shipped_model_list_is_unchanged():
    assert [m["id"] for m in _shipped()["models"]] == _SHIPPED_MODELS
    assert {m.id for m in inference.list_models()} == set(_SHIPPED_MODELS)
