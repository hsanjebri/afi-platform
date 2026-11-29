"""The learning loop's evaluation probe: the Dalila sets of #18 seen through `map_concepts`."""
from types import SimpleNamespace

import pytest

from app.learning.probe import DalilaMappingProbe
from modules.dalila_semantic.contract import InputRefused
from modules.dalila_learning.contract import ProbeUnavailable


def mapping(*iris, status="ok"):
    return SimpleNamespace(status=status, matched=[SimpleNamespace(iri=iri) for iri in iris])


def test_the_probe_reads_the_dalila_sets():
    probe = DalilaMappingProbe.from_sets()
    assert len(probe.questions) > 100
    assert all(isinstance(q, str) and q.strip() for q in probe.questions)
    assert any("TEST-A-07" in q for q in probe.questions)        # fact_exact
    assert any("TEST-Z-99" in q for q in probe.questions)        # no_answer


def test_the_probe_refuses_an_empty_snapshot():
    probe = DalilaMappingProbe(["q1", "q2"], map_fn=lambda q, **kw: mapping())
    with pytest.raises(ProbeUnavailable):
        probe.baseline()


def test_the_probe_refuses_no_question():
    with pytest.raises(ProbeUnavailable):
        DalilaMappingProbe([], map_fn=lambda q, **kw: mapping("a")).baseline()


def test_an_unreadable_set_folder_leaves_an_empty_probe(tmp_path):
    probe = DalilaMappingProbe.from_sets(tmp_path)
    assert probe.questions == ()
    with pytest.raises(ProbeUnavailable):
        probe.baseline()


def test_the_probe_scores_a_hijacked_question_as_a_change():
    def map_fn(question, staged_run=None):
        if staged_run and question == "q1":
            return mapping("hijacked")             # the staged synonym steals this question
        return mapping("a") if question == "q1" else mapping("b", "c")

    probe = DalilaMappingProbe(["q1", "q2"], map_fn=map_fn)
    base = probe.baseline()
    assert (base.unchanged, base.total, base.snapshot) == (2, 2, (("a",), ("b", "c")))
    after = probe.score(base.snapshot, staged_run="run-1")
    assert (after.unchanged, after.total) == (1, 2) and after.unchanged < base.unchanged


def test_an_unchanged_mapping_scores_the_baseline():
    probe = DalilaMappingProbe(["q1"], map_fn=lambda q, **kw: mapping("a"))
    base = probe.baseline()
    assert probe.score(base.snapshot, staged_run="run-1").unchanged == base.unchanged


def test_the_iris_are_compared_sorted():
    flip = {"order": 0}

    def map_fn(question, staged_run=None):
        flip["order"] += 1
        return mapping("b", "a") if flip["order"] % 2 else mapping("a", "b")

    probe = DalilaMappingProbe(["q1"], map_fn=map_fn)
    base = probe.baseline()
    assert probe.score(base.snapshot, staged_run="run-1").unchanged == 1


def test_an_unavailable_mapping_defers():
    probe = DalilaMappingProbe(["q1"], map_fn=lambda q, **kw: mapping(status="unavailable"))
    with pytest.raises(ProbeUnavailable):
        probe.baseline()
    ok = DalilaMappingProbe(["q1"], map_fn=lambda q, **kw: mapping("a"))
    base = ok.baseline()
    broken = DalilaMappingProbe(["q1"], map_fn=lambda q, **kw: mapping(status="unavailable"))
    with pytest.raises(ProbeUnavailable):
        broken.score(base.snapshot, staged_run="r")


def test_a_mapping_failure_defers():
    def boom(question, **kw):
        raise RuntimeError("fuseki down")

    with pytest.raises(ProbeUnavailable):
        DalilaMappingProbe(["q1"], map_fn=boom).baseline()


def test_a_refused_question_counts_as_no_match_not_a_failure():
    def map_fn(question, **kw):
        if question == "blank":
            raise InputRefused("blank")
        return mapping("a")

    base = DalilaMappingProbe(["blank", "q2"], map_fn=map_fn).baseline()
    assert base.snapshot == ((), ("a",))


def test_a_snapshot_of_another_size_defers():
    probe = DalilaMappingProbe(["q1", "q2"], map_fn=lambda q, **kw: mapping("a"))
    with pytest.raises(ProbeUnavailable):
        probe.score((("a",),), staged_run="r")
