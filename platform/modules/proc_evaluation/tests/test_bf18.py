"""BF18: the table prepares, the committee decides. No winner, no action, no model, no awardee."""
import ast
import re
import types
import typing
from pathlib import Path

import pytest
from pydantic import BaseModel

from modules.proc_evaluation import contract, models, service
from modules.proc_evaluation.tests import helpers

WINNER = re.compile(r"(rank|best|winner|award|recommend|lowest|cheapest|score|selected|preferred)", re.I)
FORBIDDEN_FUNCTION = re.compile(r"(launch|publish|award|notify|send|sign|approve)", re.I)
MODULE_DIR = Path(models.__file__).parent
MODEL_IMPORTS = ("modules.inference", "modules.agent", "modules.retrieval", "modules.grounding",
                 "modules.proc_assistant")


def _own_models() -> list[type[BaseModel]]:
    return [m for m in vars(models).values()
            if isinstance(m, type) and issubclass(m, BaseModel) and m.__module__ == models.__name__]


def _children(annotation) -> list[type[BaseModel]]:
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return [annotation]
    return [c for arg in typing.get_args(annotation) for c in _children(arg)]


def _walk(model: type[BaseModel], seen: set) -> list[str]:
    if model in seen:
        return []
    seen.add(model)
    names: list[str] = []
    for name, field in model.model_fields.items():
        names.append(name)
        for child in _children(field.annotation):
            names += _walk(child, seen)
    return names


def test_no_field_names_a_winner():
    assert _own_models()
    names = [n for m in _own_models() for n in _walk(m, set())]
    assert [n for n in names if WINNER.search(n)] == []


def test_response_never_carries_awardee(monkeypatch):
    lot = helpers.lot().model_copy(update={"awardee": "Attributaire fictif XYZ", "amount_tnd": 987654.321})
    monkeypatch.setattr(service.contracts, "list_tenders", lambda *a, **k: [lot])
    monkeypatch.setattr(service.contracts, "list_entries", lambda lot_id=None: helpers.three("90000", "100000", "110000"))
    monkeypatch.setattr(service.rules, "evaluation_screening", lambda *a, **k: types.SimpleNamespace(
        **helpers.screening().model_dump()))
    dumped = service.evaluation_table("11", helpers.OPENING).model_dump_json()
    assert "Attributaire fictif XYZ" not in dumped and "987654" not in dumped
    assert "awardee" not in dumped and "amount_tnd" not in dumped


@pytest.mark.parametrize("module", [contract, service])
def test_the_module_exposes_no_action_function(module):
    names = [n for n in dir(module) if callable(getattr(module, n)) and not n.startswith("_")
             and getattr(getattr(module, n), "__module__", "").startswith("modules.proc_evaluation")]
    assert names
    assert [n for n in names if FORBIDDEN_FUNCTION.search(n)] == []


def _sources() -> list[Path]:
    return [p for p in MODULE_DIR.rglob("*.py") if "tests" not in p.relative_to(MODULE_DIR).parts]


def test_no_model_reachable():
    assert _sources()
    for path in _sources():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
                names += [f"{node.module}.{a.name}" for a in node.names]
            for name in names:
                assert not name.startswith(MODEL_IMPORTS), (path.name, name)
            if isinstance(node, ast.Name) and node.id == "print":
                pytest.fail(f"print in {path.name}")
            if isinstance(node, ast.Name) and node.id == "logging":
                pytest.fail(f"logging in {path.name}")
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                    and isinstance(node.func.value, ast.Name) and node.func.value.id in ("log", "logger"):
                pytest.fail(f"log call in {path.name}")
