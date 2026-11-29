from modules.dalila_learning import candidate, store
from modules.dalila_learning.contract import concept_for_zone
from modules.dalila_learning.settings import DalilaLearningSettings
from modules.dalila_learning.tests.learning_helpers import feed

SETTINGS = DalilaLearningSettings(_env_file=None)
ZONES = {concept_for_zone(3), concept_for_zone(4)}


def proposals(settings=SETTINGS, **kw):
    current = store.store()
    return candidate.propose(current.counts(current.evidence_terms()), published=kw.get("published", {}),
                             live_labels=kw.get("live_labels", {}), settings=settings, known_concepts=ZONES,
                             excluded=kw.get("excluded", ()))


def test_four_conversations_are_not_enough():
    feed("lac2", 3, 4)
    assert proposals() == []


def test_five_conversations_on_two_dates_are_enough():
    feed("lac2", 3, 5, dates=2)
    (found,) = proposals()
    assert (found.term, found.concept_iri, found.conversations, found.dates) == ("lac2", concept_for_zone(3), 5, 2)


def test_five_conversations_on_one_date_are_not_enough():
    feed("lac2", 3, 5, dates=1)
    assert proposals() == []


def test_a_boundary_of_two_of_three_conversations_is_consistent():
    feed("lac2", 3, 6)
    feed("lac2", 4, 3, prefix="other")
    (found,) = proposals()        # 6 of 9 = exactly 2/3: equality passes, compared as a Fraction
    assert found.concept_iri == concept_for_zone(3)


def test_three_of_five_conversations_is_inconsistent():
    feed("lac2", 3, 3)
    feed("lac2", 4, 2, prefix="other")
    assert proposals() == []


def test_a_tie_between_two_concepts_is_dropped():
    loose = DalilaLearningSettings.model_construct(**{**SETTINGS.model_dump(), "consistency_min": 0.5})
    feed("lac2", 3, 3)
    feed("lac2", 4, 3, prefix="other")
    assert proposals(settings=loose) == []
    feed("lacx", 3, 4)
    feed("lacx", 4, 3, prefix="more")
    assert [c.term for c in proposals(settings=loose)] == ["lacx"]    # 4 of 7 passes 1/2 and has no tie


def test_collision_with_another_concept_label_is_dropped():
    feed("lac2", 3, 5)
    assert proposals(live_labels={"lac2": concept_for_zone(4)}) == []


def test_collision_with_a_published_synonym_is_dropped():
    feed("lac2", 3, 5)
    assert proposals(published={"lac2": concept_for_zone(4)}) == []


def test_a_concept_missing_from_the_ontology_is_dropped():
    feed("lac2", 9, 5)
    assert proposals() == []


def test_proposals_are_ordered_by_conversations_then_term():
    feed("bbb", 3, 6)
    feed("aaa", 3, 6)
    feed("ccc", 3, 7)
    assert [c.term for c in proposals()] == ["ccc", "aaa", "bbb"]


def test_excluded_terms_are_not_proposed():
    feed("lac2", 3, 5)
    assert proposals(excluded={"lac2"}) == []
