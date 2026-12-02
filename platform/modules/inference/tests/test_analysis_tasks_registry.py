"""The four conversation-analysis tasks of Dalila (#43): local only, background, one attempt, never a cloud model."""
from pathlib import Path

import pytest

from kernel.config import InferenceSettings, Settings
from modules.inference import contract as inference
from modules.inference.contract import DecideRequest, Message, NoModelAvailable
from modules.inference.gate import gate
from modules.inference.limiter import limit_for
from modules.inference.registry import load_registry
from modules.inference.runtime import build_runtime, shutdown
from modules.inference.tests.netaudit import NetworkAudit

TASKS = ("dalila.analysis_profile", "dalila.analysis_intent", "dalila.analysis_stage", "dalila.analysis_sentiment")
SHIPPED = Path(inference.__file__).with_name("registry.yaml")


def _specs():
    registry = load_registry(SHIPPED, allow_fake=False)
    return registry, {task: registry.task(task) for task in TASKS}


def test_four_tasks_local_only():
    _, specs = _specs()
    assert len(specs) == 4
    for spec in specs.values():
        assert spec.operation == "decide"
        assert spec.local_only is True
        assert spec.max_attempts == 1
        assert spec.fallbacks == []
        assert spec.model.startswith("ollama.")


def test_four_tasks_background_priority():
    _, specs = _specs()
    assert {spec.priority for spec in specs.values()} == {"background"}


def test_background_blocked_when_only_live_reserve_left():
    registry, specs = _specs()
    model = registry.model(specs[TASKS[0]].model)
    cap = model.max_concurrent
    assert (cap, model.live_reserve) == (2, 1)
    assert limit_for(model, "background") == 1
    assert limit_for(model, "live") == 2


@pytest.mark.parametrize("task", TASKS)
def test_cloud_adapter_refused_for_analysis_task(tmp_path, task):
    settings = InferenceSettings(_env_file=None, registry_file=SHIPPED, cache_enabled=False, meter="off",
                                 ollama_base_url="https://models.example.org", local_hosts="")
    rt = build_runtime(Settings(_env_file=None, inference=settings))
    request = DecideRequest(task=task, messages=[Message(role="user", content="x", level="public")],
                            options=["a", "b"], options_level="public")
    with NetworkAudit() as audit:
        with pytest.raises(NoModelAvailable):
            gate(rt, request, "decide")
    audit.assert_no_network()
    shutdown(rt)
