"""The HermiT child, in-process, with the reasoner call monkeypatched (no Java)."""
from __future__ import annotations

import json

import owlready2
import pytest

from modules.dalila_ontology import reasoner_child

_NT = '<http://example.test/a> <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> <http://www.w3.org/2002/07/owl#Class> .\n'


@pytest.fixture
def nt_file(tmp_path):
    path = tmp_path / "graph.nt"
    path.write_text(_NT, encoding="utf-8")
    return str(path)


def test_consistent_prints_true(monkeypatch, nt_file, capsys):
    seen = {}

    def fake(world, **kwargs):
        seen["memory"] = owlready2.reasoning.JAVA_MEMORY
        seen["kwargs"] = kwargs

    monkeypatch.setattr(owlready2, "sync_reasoner_hermit", fake)
    monkeypatch.setattr(owlready2.reasoning, "JAVA_MEMORY", 2000)
    assert reasoner_child.main([nt_file, "512"]) == 0
    assert json.loads(capsys.readouterr().out) == {"consistent": True}
    assert seen["memory"] == 512
    assert seen["kwargs"] == {"infer_property_values": False, "debug": 0}


def test_inconsistent_prints_false(monkeypatch, nt_file, capsys):
    def fake(world, **kwargs):
        raise owlready2.OwlReadyInconsistentOntologyError()

    monkeypatch.setattr(owlready2, "sync_reasoner_hermit", fake)
    assert reasoner_child.main([nt_file, "512"]) == 0
    assert json.loads(capsys.readouterr().out) == {"consistent": False}


def test_missing_java_exits_3_silently(monkeypatch, nt_file, capsys):
    def fake(world, **kwargs):
        raise OSError("java not found")

    monkeypatch.setattr(owlready2, "sync_reasoner_hermit", fake)
    assert reasoner_child.main([nt_file, "512"]) == 3
    assert capsys.readouterr().out == ""


def test_bad_arguments_exit_3_silently(capsys):
    assert reasoner_child.main([]) == 3
    assert capsys.readouterr().out == ""
