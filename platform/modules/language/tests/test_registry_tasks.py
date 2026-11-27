"""The language tasks are declared in the inference registry."""
from modules.inference import contract as inference

_LANGUAGE_TASKS = {
    "language.detect": "decide",
    "language.rewrite_reply": "generate",
    "language.arabizi_refine": "generate",
}


def test_language_tasks_registered():
    by_name = {t.task: t for t in inference.list_tasks()}
    for name, operation in _LANGUAGE_TASKS.items():
        spec = by_name[name]
        assert spec.operation == operation
        assert spec.priority == "live"
        assert spec.model == "lunaroute.chat"
        assert spec.fallbacks == ["ollama.chat"]


def test_inference_owned_tasks_still_present():
    names = {t.task for t in inference.list_tasks()}
    assert {"proc.legal_qa", "proc.summarise", "dalila.route", "proc.embed"} <= names
