import ast
import sys
import types
from pathlib import Path

import pytest
from pydantic import ValidationError

from modules.dalila_ontology import contract
from modules.language.contract import VarietyCode
import typing

PACKAGE = Path(contract.__file__).parent


def test_nine_classes_in_namespace():
    assert len(contract.CLASSES) == 9 and len(set(contract.CLASSES)) == 9
    assert all(c.startswith(contract.NAMESPACE) for c in contract.CLASSES)
    assert [c.removeprefix(contract.NAMESPACE) for c in contract.CLASSES] == [
        "Zone", "Lot", "Governorate", "Infrastructure", "Utility", "Service", "ActivitySector", "Incentive",
        "Procedure",
    ]


def test_varieties_match_language_contract():
    assert contract.VARIETIES == typing.get_args(VarietyCode)
    assert len(contract.VARIETIES) == 9


def test_models_reject_extra_fields():
    with pytest.raises(ValidationError):
        contract.Label(text="x", lang=None, extra=1)
    with pytest.raises(ValidationError):
        contract.AskResult(value=True, extra=1)
    with pytest.raises(ValidationError):
        contract.Term(kind="iri", value="v", lang=None, datatype=None, extra=1)
    with pytest.raises(ValidationError):
        contract.ConceptMatch(iri="i", kind="class", class_iri=None, extra=1)
    label = contract.Label(text="x", lang=None)
    with pytest.raises(ValidationError):
        label.text = "y"


def test_contract_forwards_arguments(monkeypatch):
    calls = []
    fake = types.ModuleType("modules.dalila_ontology.service")

    def make(name):
        def fn(*args):
            calls.append((name, args))
            return ("sentinel", name)
        return fn

    for name in ("rebuild", "check", "version", "concepts", "match_label", "select", "health"):
        setattr(fake, name, make(name))
    monkeypatch.setitem(sys.modules, "modules.dalila_ontology.service", fake)
    monkeypatch.setattr("modules.dalila_ontology.service", fake, raising=False)

    assert contract.match_label("x") == ("sentinel", "match_label")
    assert contract.select("q", {"a": 1}) == ("sentinel", "select")
    assert contract.select("q") == ("sentinel", "select")
    for name in ("rebuild", "check", "version", "concepts", "health"):
        assert getattr(contract, name)() == ("sentinel", name)
    assert calls == [
        ("match_label", ("x",)), ("select", ("q", {"a": 1})), ("select", ("q", None)),
        ("rebuild", ()), ("check", ()), ("version", ()), ("concepts", ()), ("health", ()),
    ]


def test_errors_carry_reason():
    for cls in (contract.OntologyInconsistent, contract.ReasonerUnavailable, contract.StoreUnavailable,
                contract.QueryRefused, contract.ImportChanged, contract.OntologyChanged):
        assert issubclass(cls, contract.OntologyError)
        assert cls("some_reason").reason == "some_reason"


def test_no_inference_import():
    for path in PACKAGE.rglob("*.py"):
        if "tests" in path.relative_to(PACKAGE).parts:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                assert not any(a.name.startswith("modules.inference") for a in node.names), path
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith("modules.inference"), path
                if node.module.startswith("modules.language"):
                    assert node.module == "modules.language.contract", path
                    assert {a.name for a in node.names} <= {"normalize_arabic", "VarietyCode"}, path


def test_contract_exposes_normalize_label():
    from modules.dalila_ontology.normalize import normalize_label

    assert contract.normalize_label("Lac 2") == "lac 2"
    for sample in ("Lac 2", "Terrain  À vendre", "أرض", "9at3a"):
        assert contract.normalize_label(sample) == normalize_label(sample)
