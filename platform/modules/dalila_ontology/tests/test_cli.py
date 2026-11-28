"""Command line: exit codes with a fake reasoner and fake service functions; no Java is started."""
import json
from pathlib import Path

import pytest
from rdflib import RDF, Graph

from modules.dalila_ontology import __main__ as cli
from modules.dalila_ontology import reasoner, service
from modules.dalila_ontology.contract import (
    ConsistencyReport, LoadReport, OntologyInconsistent, ReasonerUnavailable,
)

PROBES = Path(cli.__file__).parent / "probes"
LABEL_SENTINEL = "zzfakelabelzz"


def _report(consistent: bool = True) -> ConsistencyReport:
    return ConsistencyReport(consistent=consistent, reasoner="hermit", seconds=0.1)


def _load_report() -> LoadReport:
    return LoadReport(version="a" * 64, triples=10, zones=2, zones_unnamed=0, labels_generated=3, labels_skipped=0,
                      amenity_ids_unmapped=0, service_categories_unmapped=0, consistency=_report(), loaded=True)


def _fake_check(answer):
    def fake(graph, *, timeout_s, memory_mb, child_argv=None):
        return ConsistencyReport(consistent=answer(graph), reasoner="hermit", seconds=0.0)
    return fake


def _honest(graph: Graph) -> bool:
    """Inconsistent when one subject is typed in both disjoint probe classes (the only clash the probes hold)."""
    types: dict = {}
    for subject, _, cls in graph.triples((None, RDF.type, None)):
        types.setdefault(subject, set()).add(cls)
    return not any(len([c for c in classes if str(c).startswith("https://example.invalid/probe#")]) > 1
                   for classes in types.values())


def test_rebuild_exit_codes(monkeypatch, capsys):
    monkeypatch.setattr(service, "rebuild", lambda: _load_report())
    assert cli.main(["rebuild"]) == 0
    monkeypatch.setattr(service, "rebuild", lambda: (_ for _ in ()).throw(OntologyInconsistent("inconsistent")))
    assert cli.main(["rebuild"]) == 1
    assert "OntologyInconsistent" in capsys.readouterr().err


def test_check_exit_codes(monkeypatch):
    monkeypatch.setattr(service, "check", lambda: _report(True))
    assert cli.main(["check"]) == 0
    monkeypatch.setattr(service, "check", lambda: _report(False))
    assert cli.main(["check"]) == 1
    monkeypatch.setattr(service, "check", lambda: (_ for _ in ()).throw(ReasonerUnavailable("java_missing")))
    assert cli.main(["check"]) == 1


def test_verify_true_and_false(monkeypatch):
    monkeypatch.setattr(service, "verify_same_concept", lambda: True)
    assert cli.main(["verify"]) == 0
    monkeypatch.setattr(service, "verify_same_concept", lambda: False)
    assert cli.main(["verify"]) == 1


def test_selftest_correct_reasoner_passes(monkeypatch, capsys):
    monkeypatch.setattr(reasoner, "check_consistency", _fake_check(_honest))
    assert cli.main(["reasoner-selftest"]) == 0


def test_selftest_assembles_generated_graph(monkeypatch):
    sizes = []

    def spy(graph):
        sizes.append(len(graph))
        return _honest(graph)

    monkeypatch.setattr(reasoner, "check_consistency", _fake_check(spy))
    assert cli.main(["reasoner-selftest"]) == 0
    assert len(sizes) == 3 and sizes[2] > max(sizes[0], sizes[1])


def test_selftest_always_consistent_fails(monkeypatch):
    monkeypatch.setattr(reasoner, "check_consistency", _fake_check(lambda graph: True))
    assert cli.main(["reasoner-selftest"]) == 1


def test_selftest_generated_graph_inconsistent_fails(monkeypatch):
    calls = []

    def answer(graph):
        calls.append(1)
        return _honest(graph) and len(calls) != 3

    monkeypatch.setattr(reasoner, "check_consistency", _fake_check(answer))
    assert cli.main(["reasoner-selftest"]) == 1


def test_selftest_reasoner_unavailable_fails(monkeypatch, capsys):
    def raising(graph, **_):
        raise ReasonerUnavailable("java_missing")

    monkeypatch.setattr(reasoner, "check_consistency", raising)
    assert cli.main(["reasoner-selftest"]) == 1
    assert "ReasonerUnavailable" in capsys.readouterr().err


@pytest.mark.parametrize("argv", [[], ["nope"], ["rebuild", "--bogus"], ["verify", "--json"]])
def test_usage_error_is_2(argv):
    assert cli.main(argv) == 2


def test_json_output_parses_and_holds_no_label_text(monkeypatch, capsys):
    monkeypatch.setattr(service, "rebuild", lambda: _load_report())
    monkeypatch.setattr(service, "check", lambda: _report())
    for command in ("rebuild", "check"):
        assert cli.main([command, "--json"]) == 0
        out = capsys.readouterr().out
        assert isinstance(json.loads(out), dict)
        assert LABEL_SENTINEL not in out


def test_probe_files_parse():
    for name in ("consistent.ttl", "inconsistent.ttl"):
        assert len(Graph().parse(PROBES / name, format="turtle")) > 0
