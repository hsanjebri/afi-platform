"""The shipped registry holds the three assistant tasks, on the local model only."""
from modules.inference.registry import REGISTRY_FILE, load_registry

ASSISTANT_TASKS = {"proc.legal_assistant_route": "decide", "proc.legal_assistant_bind": "decide", "proc.legal_assistant_draft": "generate"}


def test_assistant_tasks_local_only():
    reg = load_registry(REGISTRY_FILE, allow_fake=False)
    specs = {t.task: t for t in reg.list_tasks()}
    for task, operation in ASSISTANT_TASKS.items():
        assert task in specs, task
        assert specs[task].operation == operation
        assert specs[task].fallbacks == []
        chain = reg.chain(task)
        assert [m.id for m in chain] == ["ollama.chat"]
        assert all(m.clearance == "confidential" for m in chain)
