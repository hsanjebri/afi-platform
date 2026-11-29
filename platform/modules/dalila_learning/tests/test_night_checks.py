"""The pure parts of the night run: candidate thresholds at their edges and the per-candidate checks."""
import pytest

from modules.dalila_learning import night, terms
from modules.dalila_learning.contract import ConceptRef
from modules.dalila_learning.night import NightPorts
from modules.dalila_learning.settings import DalilaLearningSettings
from modules.dalila_learning.store import ConceptEvidence, TermEvidence

G1 = ConceptRef(kind="governorate", code=1)
G2 = ConceptRef(kind="governorate", code=2)
Z3 = ConceptRef(kind="zone", code=3)
Z4 = ConceptRef(kind="zone", code=4)
SETTINGS = DalilaLearningSettings()


def _evidence(term="sfa9s", lead=(5, 2), others=(), total=None) -> TermEvidence:
    by = {G1: ConceptEvidence(*lead)}
    for concept, (n, d) in zip((G2, Z3, Z4), others):
        by[concept] = ConceptEvidence(n, d)
    return TermEvidence(term=term, total_conversations=total or sum(e.conversations for e in by.values()),
                        by_concept=by)


def _found(*items, settings=SETTINGS, skip=None):
    return night.candidates(list(items), settings, skip)


# -- thresholds

def test_defaults_are_the_floors():
    assert (SETTINGS.min_conversations, SETTINGS.min_dates, SETTINGS.max_publications) == (5, 2, 10)
    assert SETTINGS.min_consistency == 0.8


@pytest.mark.parametrize("conversations,expected", [(4, 0), (5, 1), (6, 1)])
def test_conversation_edge(conversations, expected):
    assert len(_found(_evidence(lead=(conversations, 2)))) == expected


@pytest.mark.parametrize("dates,expected", [(1, 0), (2, 1), (3, 1)])
def test_date_edge(dates, expected):
    assert len(_found(_evidence(lead=(5, dates)))) == expected


@pytest.mark.parametrize("lead,other,expected", [
    (4, 1, 1),      # 4/5 = 0.8 passes
    (3, 1, 0),      # 3/4 = 0.75 fails
    (8, 2, 1),      # 8/10 passes
    (7, 2, 0),      # 7/9 fails
])
def test_consistency_boundary_at_0_8(lead, other, expected):
    # the lead needs 5 conversations to count, so scale: (lead*2 of total*2) keeps the ratio and clears the floor
    evidence = _evidence(lead=(lead * 2, 2), others=((other * 2, 2),))
    assert len(_found(evidence)) == expected


def test_consistency_exactly_four_fifths_with_five_conversations_needs_a_sixth_voice():
    # 5 of 6 passes the share but 5/5 + 1 other is 5/6 >= 0.8; 5 of 7 fails
    assert len(_found(_evidence(lead=(5, 2), others=((1, 1),)))) == 1
    assert len(_found(_evidence(lead=(5, 2), others=((2, 1),)))) == 0


def test_denominator_is_all_concepts_overlapping_and_disjoint():
    # overlapping conversations are one conversation (the store counts distinct ones): total is given by the store
    overlapping = _evidence(lead=(5, 2), others=((1, 1),), total=6)
    assert len(_found(overlapping)) == 1
    # disjoint evidence: 5 + 2 + 1 distinct conversations, 5/8 fails
    disjoint = _evidence(lead=(5, 2), others=((2, 1), (1, 1)))
    assert disjoint.total_conversations == 8
    assert _found(disjoint) == []


def test_a_tie_for_the_lead_is_not_enough():
    assert _found(_evidence(lead=(6, 2), others=((6, 2),))) == []


def test_skip_drops_a_handled_term():
    assert _found(_evidence(), skip=lambda term, concept: term == "sfa9s") == []
    assert len(_found(_evidence(), skip=lambda term, concept: False)) == 1


def test_candidates_ordered_by_conversations_then_term():
    found = _found(_evidence("b", lead=(5, 2)), _evidence("a", lead=(5, 2)), _evidence("c", lead=(7, 2)))
    assert [c.term for c in found] == ["c", "a", "b"]
    assert found[0].consistency == "7/7"


def test_settings_cannot_weaken_the_floors():
    for field, value in (("min_conversations", 4), ("min_dates", 1), ("min_consistency", 0.79),
                         ("max_publications", 11)):
        with pytest.raises(ValueError):
            DalilaLearningSettings(**{field: value})


# -- checks

PORTS = NightPorts(labels=lambda: {}, ontology_match=lambda term: [], zone_iri=lambda code: f"zone/{code}")
LABELS = {G1: ["Ariana", "أريانة"], G2: ["Bizerte"], Z3: ["Tunis Centre"], Z4: ["La Marsa"]}


def _candidate(term="sfa9s", concept=G1):
    return night.Candidate(term=term, concept=concept, conversations=5, dates=2, total=5)


def _check(candidate=None, labels=LABELS, view=None, ports=PORTS, **kw):
    return night.check(candidate or _candidate(), labels=labels, view=view or {}, ports=ports, **kw)


def test_clean_candidate_passes():
    assert _check() == night.Verdict("pass")


@pytest.mark.parametrize("term", ["a", "x" * 41, "un deux trois quatre cinq", "sfax صفاقس", "Sfax", "sfax  x"])
def test_bounds_rejected(term):
    assert _check(_candidate(term)) == night.Verdict("reject", "bounds")


def test_guards_finding_rejected(monkeypatch):
    monkeypatch.setattr(terms, "guards_problem", lambda text: "guards_finding")
    assert _check() == night.Verdict("reject", "guards_finding")
    monkeypatch.setattr(terms, "guards_problem", lambda text: "guards_refused")
    assert _check() == night.Verdict("reject", "guards_refused")


def test_already_a_label_of_its_own_concept():
    assert _check(_candidate("ariana", G1)) == night.Verdict("reject", "already_a_label")


def test_label_collision_with_another_governorate_and_a_zone():
    assert _check(_candidate("bizerte", G1)) == night.Verdict("reject", "label_collision")
    assert _check(_candidate("la marsa", G1)) == night.Verdict("reject", "label_collision")
    assert _check(_candidate("ariana", Z3)) == night.Verdict("reject", "label_collision")


def test_synonym_collision_with_another_synonym():
    assert _check(view={"sfa9s": G2}) == night.Verdict("reject", "synonym_collision")


def test_ontology_collision_zone_own_iri_allowed_other_refused():
    own = NightPorts(ontology_match=lambda term: ["zone/3"], zone_iri=lambda code: f"zone/{code}")
    assert _check(_candidate("tounes", Z3), ports=own) == night.Verdict("pass")
    other = NightPorts(ontology_match=lambda term: ["zone/9"], zone_iri=lambda code: f"zone/{code}")
    assert _check(_candidate("tounes", Z3), ports=other) == night.Verdict("reject", "ontology_collision")
    both = NightPorts(ontology_match=lambda term: ["zone/3", "zone/9"], zone_iri=lambda code: f"zone/{code}")
    assert _check(_candidate("tounes", Z3), ports=both) == night.Verdict("reject", "ontology_collision")


def test_ontology_collision_governorate_any_iri_refused():
    ports = NightPorts(ontology_match=lambda term: ["zone/1"], zone_iri=lambda code: f"zone/{code}")
    assert _check(ports=ports) == night.Verdict("reject", "ontology_collision")


def test_ontology_unavailable_defers():
    def down(term):
        raise RuntimeError("ontology down")
    assert _check(ports=NightPorts(ontology_match=down)) == night.Verdict("defer", "ontology_unavailable")


def test_labels_unavailable_defers():
    assert _check(labels=None) == night.Verdict("defer", "labels_unavailable")


def test_probe_regressed():
    # a stub probe that finds one more failing word once the candidate is in the view
    def probe(view, labels):
        return {"sfa9s"} if "sfa9s" in view else set()
    assert _check(probe_fn=probe) == night.Verdict("reject", "probe_regressed")


def test_probe_failures_that_were_already_there_do_not_block():
    assert _check(probe_fn=lambda view, labels: {"old"}) == night.Verdict("pass")


# -- the matcher probe itself

def test_probe_sound_view_is_empty():
    assert night.probe({"sfa9s": G1}, LABELS) == set()


def test_probe_finds_a_synonym_shadowed_by_another_label():
    assert night.probe({"bizerte": G1}, LABELS) == {"bizerte"}


def test_probe_finds_a_label_shared_by_two_concepts():
    assert night.probe({}, {G1: ["Tunis"], G2: ["tunis"]}) == {"tunis"}
