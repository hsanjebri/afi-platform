"""The estimated amount is confidential. Preparation calls no model, so it cannot reach one; it is also absent from
every conversation state, audit event and log line written while a person prepares a tender."""
import ast
import logging
from pathlib import Path

import pytest

from modules.agent import contract as agent
from modules.audit import contract as audit
from modules.inference import contract as inference
from modules.proc_conversation import contract as conversation
from modules.proc_preparation.tests.preparation_helpers import ESTIMATE_PLAIN, ESTIMATE_TEXT, JURY_AR, JURY_FR, walk

MODULE = Path(__file__).resolve().parents[1]
FORBIDDEN_IMPORTS = ("modules.inference", "modules.agent", "modules.proc_conversation")
NEEDLES = (ESTIMATE_PLAIN, ESTIMATE_TEXT, "153 456", "153 456", "153 456", "153456")

FR = {"nature": "fournitures", "it_marker": "oui", "amount": ESTIMATE_TEXT, "quantity_lots": "50 ordinateurs en 1 lot",
      "delivery_date": "15/03/2027", "planned_opening": "22/12/2026", "budget_line": "Ligne 12", "in_plan": "non"}
AR = {"amount": "153456", "quantity_lots": "٥٠ حاسوب في ١ قسط", "delivery_date": "١٥/٠٣/٢٠٢٧",
      "planned_opening": "٢٢/١٢/٢٠٢٦", "budget_line": "البند 12", "in_plan": "لا"}


def module_files():
    return [p for p in MODULE.rglob("*.py") if "tests" not in p.relative_to(MODULE).parts]


def test_no_module_file_imports_a_model_or_a_conversation_store():
    found = []
    for path in module_files():
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            found += [(path.name, n) for n in names if n.startswith(FORBIDDEN_IMPORTS)]
    assert found == []


def test_the_module_files_are_found():
    assert {p.name for p in module_files()} >= {"service.py", "steps.py", "sequence.py", "texts.py", "models.py"}


@pytest.fixture
def watch(monkeypatch, caplog):
    """Every way out of the process the estimate could take: model calls, conversation saves, audit events, logs."""
    calls = {"model": [], "conversation": [], "audit": []}

    def forbid(name):
        def refuse(*args, **kwargs):
            calls["model"].append(name)
            raise AssertionError(f"{name}: a model must not be called while preparing a tender")
        return refuse

    for name in ("generate", "stream", "decide", "embed", "transcribe", "speak"):
        monkeypatch.setattr(inference, name, forbid(f"inference.{name}"))
    monkeypatch.setattr(agent, "run", forbid("agent.run"))
    monkeypatch.setattr(conversation, "save", lambda *a, **k: calls["conversation"].append(a))
    monkeypatch.setattr(conversation, "begin", lambda *a, **k: calls["conversation"].append(a))
    monkeypatch.setattr(audit, "record", lambda event: calls["audit"].append(event) or event)
    caplog.set_level(logging.DEBUG)
    return calls


@pytest.mark.parametrize("question,answers,language", [(JURY_FR, FR, "fr"), (JURY_AR, AR, "ar")])
def test_full_walk_calls_no_model_and_stores_nothing(watch, caplog, question, answers, language):
    asked, answer = walk(question, answers, language=language)
    assert answer.outcome == "prepared" and "amount" in asked
    assert watch == {"model": [], "conversation": [], "audit": []}
    assert not any(needle in caplog.text for needle in NEEDLES)


def test_the_estimate_is_in_no_text_the_server_writes_outside_the_amount_sentence(watch):
    _, answer = walk(JURY_FR, FR)
    amount_sentence = [s for s in answer.sentences if s.kind == "amount"]
    assert len(amount_sentence) == 1                                   # the one place the person's own figure is echoed
    for sentence in answer.sentences:
        if sentence.kind != "amount":
            assert not any(needle in sentence.text for needle in NEEDLES)
    for step in answer.steps:
        assert not any(needle in step.model_dump_json() for needle in NEEDLES)
    for item in answer.documents:
        assert not any(needle in item.model_dump_json() for needle in NEEDLES)


def test_the_answer_says_it_is_confidential():
    assert walk(JURY_FR, FR)[1].level == "confidential"
