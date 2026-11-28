"""The briefing tasks are declared in the inference registry and reach only local models."""
from pathlib import Path

import yaml

from modules.inference import contract as inference
from modules.inference.contract import LOCAL_PROVIDERS
from modules.proc_assistant.briefing import BIND_TASK, DRAFT_TASK, ROUTE_TASK, build_spec

_TASKS = {ROUTE_TASK: "decide", BIND_TASK: "decide", DRAFT_TASK: "generate"}


def _shipped_text() -> str:
    return Path(inference.__file__).with_name("registry.yaml").read_text(encoding="utf-8")


def _shipped() -> dict:
    return yaml.safe_load(_shipped_text())


def _local_only_problems(registry_text: str) -> list[str]:
    """What is wrong, in a registry text, with how the briefing tasks and models are declared."""
    data = yaml.safe_load(registry_text)
    models = {m["id"]: m for m in data["models"]}
    problems = []
    for name in _TASKS:
        task = next((t for t in data["tasks"] if t["task"] == name), None)
        if task is None:
            problems.append(f"{name} is not declared")
            continue
        if task["model"] != "ollama.chat":
            problems.append(f"{name} uses {task['model']}")
        if task.get("fallbacks"):
            problems.append(f"{name} has fallbacks {task['fallbacks']}")
    if models["ollama.chat"]["provider"] not in LOCAL_PROVIDERS:
        problems.append("ollama.chat is not local")
    problems += [f"model {i} is named after the briefing" for i in models if i.startswith("proc.") or "briefing" in i]
    return problems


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


def test_briefing_adds_no_model_and_uses_only_the_local_one():
    assert _local_only_problems(_shipped_text()) == []
    assert {m.id: m.provider for m in inference.list_models()}["ollama.chat"] in LOCAL_PROVIDERS


def test_the_check_bites_on_an_external_model_or_fallback():
    text = _shipped_text()
    external = text.replace(
        "{task: proc.briefing_draft, operation: generate, priority: live, model: ollama.chat}",
        "{task: proc.briefing_draft, operation: generate, priority: live, model: lunaroute.chat}")
    assert external != text and _local_only_problems(external)
    fallback = text.replace(
        "{task: proc.briefing_route, operation: decide, priority: live, model: ollama.chat}",
        "{task: proc.briefing_route, operation: decide, priority: live, model: ollama.chat, fallbacks: [lunaroute.chat]}")
    assert fallback != text and _local_only_problems(fallback)
    own_model = text.replace("  - id: azure.tts", "  - id: proc.briefing_chat\n    provider: ollama\n    name: x\n"
                             "    clearance: confidential\n    operations: [generate]\n  - id: azure.tts")
    assert own_model != text and _local_only_problems(own_model)
