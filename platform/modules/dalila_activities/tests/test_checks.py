"""Both checks over the active, frozen confirmation snapshot. All zones, documents and clauses are invented."""
from datetime import UTC, datetime, timedelta

import pytest

from modules.dalila_activities import checks, contract
from modules.dalila_activities.contract import (
    Actor, Cues, Neighbour, NewRow, ProposedRow, Vocabulary, VocabularyEntry,
)
from modules.dalila_activities.store import MemoryStore
from modules.dalila_activities.tests.store_cases import T0, fingerprint

ZONE = 7
OTHER_ZONE = 8
ACTOR = Actor(id="reviewer", name="Reviewer One")
Q_PLASTICS = "Les activites de plasturgie sont interdites."
Q_TEXTILES = "Les activites textiles sont autorisees."
Q_FOOD = "L'agroalimentaire est admis sous reserve d'une distance."


def make_vocab(fingerprint_value="vfp1", plastics_terms=("plasturgie", "plastiques"), textiles_terms=("textile",)):
    return Vocabulary(
        status="to_confirm", version=1, fingerprint=fingerprint_value, specification_doc_types=["cahier_charges"],
        cues=Cues(forbidden=["interdi"], allowed=["autoris"], conditional=["sous reserve"], adjacency=["voisin"]),
        entries=[
            VocabularyEntry(id="plastics", label_fr="Plasturgie", label_ar="x", terms=list(plastics_terms)),
            VocabularyEntry(id="textiles", label_fr="Textile", label_ar="x", terms=list(textiles_terms)),
            VocabularyEntry(id="food", label_fr="Agro", label_ar="x", terms=["agroalimentaire"]),
            VocabularyEntry(id="chemicals", label_fr="Chimie", label_ar="x", terms=["chimie"]),
        ])


def act(activity_id, status, quote, condition=None, page=1):
    return ProposedRow(kind="activity", activity_id=activity_id, status=status, quote=quote, page=page,
                       condition=condition)


def adj(activity_id, other, status="forbidden", quote="Ces deux activites ne sont pas voisines.", condition=None):
    return ProposedRow(kind="adjacency", activity_id=activity_id, other_activity_id=other, status=status, quote=quote,
                       page=1, condition=condition)


def confirm(store, vocab, zone=ZONE):
    rows, documents = store.list_rows(zone), store.list_documents(zone)
    fp = fingerprint(rows, documents)
    attempt = store.begin_confirmation(zone, fp, fingerprint, vocab.fingerprint, vocab.status, ACTOR, False, 0, 0, "n")
    result, active = store.activate_confirmation(attempt.id, fingerprint)
    assert result == "activated"
    return active


def read(store, rows, sha="a" * 64, zone=ZONE, zone_document_id=1):
    return store.save_extraction(zone, zone_document_id, "specs.pdf", sha,
                                 [(1, "text_layer", "page one"), (2, "text_layer", "page two")], rows, T0)


def confirmed(rows, vocab=None):
    store = MemoryStore()
    vocab = vocab or make_vocab()
    document = read(store, rows)
    confirmation = confirm(store, vocab)
    return store, vocab, document, confirmation


class FakeDirectory:
    def __init__(self, lots=None):
        self.lots = lots if lots is not None else {100: ZONE, 200: OTHER_ZONE}

    def lot_zone(self, lot_id):
        return self.lots.get(lot_id)


class FakeSource:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def neighbours(self, zone_code, lot_id):
        self.calls.append((zone_code, lot_id))
        return self.result


def neighbour_answer(store, vocab, result, activity="plasturgie", lot=100, zone=ZONE):
    return checks.check_neighbours(store, vocab, FakeDirectory(), FakeSource(result), zone, lot, activity)


# ------------------------------------------------------------------ activity check

def test_check_before_confirmation_is_not_confirmed():
    store = MemoryStore()
    read(store, [act("plastics", "forbidden", Q_PLASTICS)])
    answer = checks.check_activity(store, make_vocab(), ZONE, "plasturgie")
    assert (answer.answer, answer.reason, answer.stale_because) == ("not_confirmed", "zone_not_confirmed", None)
    assert answer.citations == [] and answer.activity_id is None


def test_forbidden_with_citation():
    store, vocab, document, confirmation = confirmed([act("plastics", "forbidden", Q_PLASTICS)])
    answer = checks.check_activity(store, vocab, ZONE, "  Plasturgie ")
    assert answer.answer == "forbidden" and answer.activity_id == "plastics" and answer.query == "Plasturgie"
    assert answer.confirmation_id == confirmation.id and answer.confirmed_at == confirmation.confirmed_at
    assert answer.labels == {"fr": "interdite", "ar": "ممنوعة"}
    [citation] = answer.citations
    assert (citation.document_id, citation.zone_document_id, citation.file_name, citation.sha256, citation.page,
            citation.quote, citation.rule_kind) == (document.id, 1, "specs.pdf", "a" * 64, 1, Q_PLASTICS, "contractual")


def test_allowed():
    store, vocab, _, _ = confirmed([act("textiles", "allowed", Q_TEXTILES)])
    answer = checks.check_activity(store, vocab, ZONE, "textile")
    assert answer.answer == "allowed" and answer.conditions == [] and len(answer.citations) == 1


def test_conditional_lists_conditions():
    store, vocab, _, _ = confirmed([
        act("food", "conditional", Q_FOOD, condition="a 50 m des habitations"),
        act("food", "conditional", Q_FOOD + " Bis.", condition="avec une etude d'impact", page=2)])
    answer = checks.check_activity(store, vocab, ZONE, "agroalimentaire")
    assert answer.answer == "conditional"
    assert answer.conditions == ["a 50 m des habitations", "avec une etude d'impact"]
    assert [c.page for c in answer.citations] == [1, 2]


def test_no_clause_is_unknown():
    store, vocab, _, _ = confirmed([act("plastics", "forbidden", Q_PLASTICS)])
    answer = checks.check_activity(store, vocab, ZONE, "textile")
    assert (answer.answer, answer.reason, answer.activity_id, answer.citations) == ("unknown", "no_clause", "textiles", [])


def test_zone_without_any_row_confirmed_answers_no_clause():
    store, vocab, _, _ = confirmed([])
    assert checks.check_activity(store, vocab, ZONE, "textile").reason == "no_clause"


def test_unknown_and_ambiguous_activity():
    store, vocab, _, _ = confirmed([act("plastics", "forbidden", Q_PLASTICS)])
    unknown = checks.check_activity(store, vocab, ZONE, "boulangerie")
    assert (unknown.answer, unknown.reason, unknown.candidates, unknown.activity_id) == (
        "unknown", "activity_not_in_vocabulary", [], None)
    ambiguous = checks.check_activity(store, vocab, ZONE, "plasturgie et textile")
    assert (ambiguous.answer, ambiguous.reason, ambiguous.candidates, ambiguous.activity_id) == (
        "unknown", "ambiguous_activity", ["plastics", "textiles"], None)


def test_query_of_200_chars_accepted_201_refused(monkeypatch):
    monkeypatch.setenv("DALILA_ACTIVITIES_STORE", "memory")
    check = contract.check_activity
    assert check(ZONE, "a" * 200).answer == "not_confirmed"
    with pytest.raises(ValueError):
        check(ZONE, "a" * 201)
    with pytest.raises(ValueError):
        checks.check_activity(MemoryStore(), make_vocab(), ZONE, "a" * 201)


def test_blank_query_refused():
    with pytest.raises(ValueError):
        contract.check_activity(ZONE, "   ")
    with pytest.raises(ValueError):
        checks.check_activity(MemoryStore(), make_vocab(), ZONE, "")


def test_edit_after_confirmation_does_not_change_the_answer():
    store, vocab, _, _ = confirmed([act("plastics", "forbidden", Q_PLASTICS)])
    row = store.list_rows(ZONE)[0]
    assert store.save_row(row.model_copy(update={"status": "allowed"}), row.version) is not None
    store.insert_row(NewRow(kind="activity", activity_id="plastics", status="allowed", quote=Q_TEXTILES, zone_code=ZONE,
                            document_id=row.document_id, page=1), "person")
    answer = checks.check_activity(store, vocab, ZONE, "plasturgie")
    assert answer.answer == "forbidden" and len(answer.citations) == 1
    assert answer.citations[0].quote == Q_PLASTICS


def test_new_confirmation_after_an_edit_changes_the_answer():
    store, vocab, _, first = confirmed([act("plastics", "forbidden", Q_PLASTICS)])
    row = store.list_rows(ZONE)[0]
    store.save_row(row.model_copy(update={"status": "allowed"}), row.version)
    second = confirm(store, vocab)
    answer = checks.check_activity(store, vocab, ZONE, "plasturgie")
    assert answer.answer == "allowed" and answer.confirmation_id == second.id != first.id


def test_new_document_version_makes_the_confirmation_stale():
    store, vocab, _, _ = confirmed([act("plastics", "forbidden", Q_PLASTICS)])
    read(store, [], sha="b" * 64)
    answer = checks.check_activity(store, vocab, ZONE, "plasturgie")
    assert (answer.answer, answer.reason, answer.stale_because) == ("not_confirmed", "confirmation_stale",
                                                                    "document_changed")
    assert answer.citations == []


def _later():
    return datetime.now(UTC) + timedelta(hours=1)


def test_document_read_after_a_zero_row_confirmation_makes_it_stale():
    store, vocab, _, _ = confirmed([])
    assert checks.check_activity(store, vocab, ZONE, "plasturgie").reason == "no_clause"
    store.save_extraction(ZONE, 2, "new.pdf", "c" * 64, [(1, "text_layer", "page")], [], _later())
    answer = checks.check_activity(store, vocab, ZONE, "plasturgie")
    assert (answer.answer, answer.reason, answer.stale_because) == ("not_confirmed", "confirmation_stale",
                                                                    "document_changed")
    assert neighbour_answer(store, vocab, []).stale_because == "document_changed"


def test_second_document_read_for_the_zone_makes_a_confirmation_on_the_first_stale():
    store, vocab, _, _ = confirmed([act("plastics", "forbidden", Q_PLASTICS)])
    assert checks.check_activity(store, vocab, ZONE, "plasturgie").answer == "forbidden"
    store.save_extraction(ZONE, 2, "second.pdf", "d" * 64, [(1, "text_layer", "page")], [], _later())
    answer = checks.check_activity(store, vocab, ZONE, "plasturgie")
    assert (answer.answer, answer.stale_because) == ("not_confirmed", "document_changed")


def test_document_of_another_zone_does_not_make_a_confirmation_stale():
    store, vocab, _, _ = confirmed([act("plastics", "forbidden", Q_PLASTICS)])
    store.save_extraction(OTHER_ZONE, 3, "other.pdf", "e" * 64, [(1, "text_layer", "page")], [], _later())
    assert checks.check_activity(store, vocab, ZONE, "plasturgie").answer == "forbidden"


def test_revisions_a_b_a_make_a_confirmation_on_b_stale():
    store = MemoryStore()
    vocab = make_vocab()
    a = read(store, [], sha="a" * 64)
    read(store, [act("plastics", "forbidden", Q_PLASTICS)], sha="b" * 64)
    confirm(store, vocab)
    assert checks.check_activity(store, vocab, ZONE, "plasturgie").answer == "forbidden"
    store.make_current(a.id, T0)
    answer = checks.check_activity(store, vocab, ZONE, "plasturgie")
    assert (answer.answer, answer.reason, answer.stale_because) == ("not_confirmed", "confirmation_stale",
                                                                    "document_changed")
    assert neighbour_answer(store, vocab, []).stale_because == "document_changed"


def test_vocabulary_change_makes_the_confirmation_stale():
    store, vocab, _, _ = confirmed([act("plastics", "forbidden", Q_PLASTICS),
                                    adj("plastics", "textiles")])
    # the term moves from forbidden plastics to allowed textiles, the vocabulary is reloaded
    moved = make_vocab("vfp2", plastics_terms=("plastiques",), textiles_terms=("textile", "plasturgie"))
    answer = checks.check_activity(store, moved, ZONE, "plasturgie")
    assert (answer.answer, answer.reason, answer.stale_because) == ("not_confirmed", "confirmation_stale",
                                                                    "vocabulary_changed")
    assert answer.citations == []
    neighbours = neighbour_answer(store, moved, [], activity="plasturgie")
    assert (neighbours.answer, neighbours.reason, neighbours.stale_because) == (
        "not_confirmed", "confirmation_stale", "vocabulary_changed")
    assert neighbours.findings == []
    # the same confirmation still answers with the vocabulary it was confirmed on
    assert checks.check_activity(store, vocab, ZONE, "plasturgie").answer == "forbidden"


def test_adjacency_rows_do_not_answer_the_activity_check():
    store, vocab, _, _ = confirmed([adj("plastics", "textiles")])
    answer = checks.check_activity(store, vocab, ZONE, "plasturgie")
    assert (answer.answer, answer.reason) == ("unknown", "no_clause")


def test_conflicting_snapshot_statuses_are_never_resolved():
    store, vocab, _, _ = confirmed([act("plastics", "forbidden", Q_PLASTICS),
                                    act("plastics", "allowed", Q_TEXTILES, page=2)])
    answer = checks.check_activity(store, vocab, ZONE, "plasturgie")
    assert (answer.answer, answer.reason) == ("unknown", "conflicting_rows") and len(answer.citations) == 2


def test_other_zones_confirmation_is_not_used():
    store, vocab, _, _ = confirmed([act("plastics", "forbidden", Q_PLASTICS)])
    assert checks.check_activity(store, vocab, OTHER_ZONE, "plasturgie").reason == "zone_not_confirmed"


# ------------------------------------------------------------------ neighbour check

def test_neighbours_not_confirmed():
    store = MemoryStore()
    read(store, [adj("plastics", "textiles")])
    source = FakeSource([])
    answer = checks.check_neighbours(store, make_vocab(), FakeDirectory(), source, ZONE, 100, "plasturgie")
    assert (answer.answer, answer.reason, answer.labels["fr"]) == ("not_confirmed", "zone_not_confirmed",
                                                                    "non confirmée")
    assert answer.findings == [] and source.calls == []


def test_activity_failures_are_undetermined_with_the_reason():
    store, vocab, _, _ = confirmed([adj("plastics", "textiles")])
    assert neighbour_answer(store, vocab, [], activity="boulangerie").reason == "activity_not_in_vocabulary"
    ambiguous = neighbour_answer(store, vocab, [], activity="plasturgie et textile")
    assert (ambiguous.answer, ambiguous.reason) == ("undetermined", "ambiguous_activity")


def test_lot_not_found_and_lot_in_another_zone():
    store, vocab, _, _ = confirmed([adj("plastics", "textiles")])
    missing = neighbour_answer(store, vocab, [], lot=999)
    assert (missing.answer, missing.reason) == ("undetermined", "lot_not_found")
    other = neighbour_answer(store, vocab, [], lot=200)
    assert (other.answer, other.reason) == ("undetermined", "lot_not_in_zone")


def test_no_adjacency_rule():
    store, vocab, _, _ = confirmed([act("plastics", "forbidden", Q_PLASTICS), adj("food", "chemicals")])
    answer = neighbour_answer(store, vocab, [])
    assert (answer.answer, answer.findings, answer.reasons) == ("no_rule", [], [])


def test_unavailable_source_is_undetermined_and_lists_the_rules():
    store, vocab, document, _ = confirmed([adj("plastics", "textiles")])
    answer = neighbour_answer(store, vocab, None)
    assert answer.answer == "undetermined" and answer.reasons == ["neighbours_unavailable"]
    [finding] = answer.findings
    assert (finding.outcome, finding.why, finding.partner_activity_id) == ("not_evaluable", "neighbours_unavailable",
                                                                           "textiles")
    assert finding.citation.quote == "Ces deux activites ne sont pas voisines."
    assert finding.citation.rule_kind == "contractual" and finding.citation.document_id == document.id
    assert answer.neighbours_checked == 0


def test_shipped_unavailable_source_gives_undetermined():
    from modules.dalila_activities.ports import UnavailableNeighbours
    store, vocab, _, _ = confirmed([adj("plastics", "textiles")])
    answer = checks.check_neighbours(store, vocab, FakeDirectory(), UnavailableNeighbours(), ZONE, 100, "plasturgie")
    assert answer.answer == "undetermined" and len(answer.findings) == 1


def test_breach_names_the_neighbour_lot_and_is_incompatible():
    store, vocab, _, _ = confirmed([adj("plastics", "textiles")])
    answer = neighbour_answer(store, vocab, [Neighbour(lot_id=11, activity_id="textiles"),
                                             Neighbour(lot_id=12, activity_id="food"),
                                             Neighbour(lot_id=13, activity_id="textiles")])
    assert answer.answer == "incompatible" and answer.reasons == [] and answer.neighbours_checked == 3
    [finding] = answer.findings
    assert (finding.outcome, finding.neighbour_lot_ids, finding.why) == ("breach", [11, 13], None)
    assert answer.labels["fr"] == "incompatible"


def test_pair_rule_is_symmetric():
    store, vocab, _, _ = confirmed([adj("plastics", "textiles")])
    from_textiles = neighbour_answer(store, vocab, [Neighbour(lot_id=5, activity_id="plastics")], activity="textile")
    assert from_textiles.answer == "incompatible"
    assert from_textiles.findings[0].partner_activity_id == "plastics"
    assert from_textiles.findings[0].neighbour_lot_ids == [5]
    from_plastics = neighbour_answer(store, vocab, [Neighbour(lot_id=5, activity_id="plastics")])
    assert from_plastics.answer == "compatible"  # a plastics neighbour is not the partner of plastics here


def test_same_activity_pair():
    store, vocab, _, _ = confirmed([adj("plastics", "plastics")])
    answer = neighbour_answer(store, vocab, [Neighbour(lot_id=5, activity_id="plastics")])
    assert answer.answer == "incompatible" and answer.findings[0].partner_activity_id == "plastics"
    assert neighbour_answer(store, vocab, [Neighbour(lot_id=5, activity_id="food")]).answer == "compatible"


def test_all_neighbours_clear_is_compatible():
    store, vocab, _, _ = confirmed([adj("plastics", "textiles")])
    answer = neighbour_answer(store, vocab, [Neighbour(lot_id=5, activity_id="food")])
    assert (answer.answer, answer.reasons, answer.findings[0].outcome) == ("compatible", [], "clear")
    empty = neighbour_answer(store, vocab, [])
    assert empty.answer == "compatible" and empty.neighbours_checked == 0


def test_unknown_neighbour_activity_is_not_evaluable():
    store, vocab, _, _ = confirmed([adj("plastics", "textiles")])
    answer = neighbour_answer(store, vocab, [Neighbour(lot_id=5, activity_id="food"), Neighbour(lot_id=6)])
    assert answer.answer == "undetermined" and answer.reasons == ["neighbour_unknown"]
    assert answer.findings[0].why == "neighbour_unknown"


def test_known_partner_beside_unknown_neighbour_is_still_a_breach():
    store, vocab, _, _ = confirmed([adj("plastics", "textiles")])
    answer = neighbour_answer(store, vocab, [Neighbour(lot_id=5, activity_id="textiles"), Neighbour(lot_id=6)])
    assert answer.answer == "incompatible"


def test_clear_plus_conditional_is_undetermined():
    store, vocab, _, _ = confirmed([
        adj("plastics", "textiles"),
        adj("plastics", "chemicals", status="conditional", condition="a 100 m de distance",
            quote="Plasturgie et chimie a 100 m de distance.")])
    answer = neighbour_answer(store, vocab, [Neighbour(lot_id=5, activity_id="food")])
    assert answer.answer == "undetermined" and answer.reasons == ["conditional_rule"]
    outcomes = sorted((f.partner_activity_id, f.outcome) for f in answer.findings)
    assert outcomes == [("chemicals", "not_evaluable"), ("textiles", "clear")]
    conditional = next(f for f in answer.findings if f.why == "conditional_rule")
    assert conditional.condition == "a 100 m de distance"


def test_rule_without_partner_is_not_evaluable():
    store, vocab, _, _ = confirmed([
        ProposedRow(kind="adjacency", activity_id="plastics", other_activity_id=None, status="conditional",
                    condition="a 30 m du bord", quote="Plasturgie a 30 m du bord de la zone.", page=1)])
    answer = neighbour_answer(store, vocab, [])
    assert answer.reasons == ["conditional_rule"] and answer.findings[0].partner_activity_id is None
    store, vocab, _, _ = confirmed([adj("plastics", None)])
    answer = neighbour_answer(store, vocab, [])
    assert (answer.answer, answer.reasons, answer.findings[0].why) == ("undetermined", ["no_partner"], "no_partner")


def test_rule_without_partner_applies_only_to_its_activity():
    store, vocab, _, _ = confirmed([adj("plastics", None)])
    assert neighbour_answer(store, vocab, [], activity="textile").answer == "no_rule"


def test_breach_wins_over_not_evaluable():
    store, vocab, _, _ = confirmed([
        adj("plastics", "textiles"),
        adj("plastics", "chemicals", status="conditional", condition="a 100 m de distance",
            quote="Plasturgie et chimie a 100 m de distance."),
        adj("plastics", None)])
    answer = neighbour_answer(store, vocab, [Neighbour(lot_id=5, activity_id="textiles")])
    assert answer.answer == "incompatible" and answer.reasons == []
    assert sorted(f.outcome for f in answer.findings) == ["breach", "not_evaluable", "not_evaluable"]


def test_every_finding_carries_a_citation():
    store, vocab, document, _ = confirmed([
        adj("plastics", "textiles"), adj("chemicals", "plastics"),
        adj("plastics", "food", status="conditional", condition="a 10 m", quote="Plasturgie et agro a 10 m.")])
    answer = neighbour_answer(store, vocab, None)
    assert len(answer.findings) == 3
    for finding in answer.findings:
        assert finding.citation.document_id == document.id and finding.citation.rule_kind == "contractual"
        assert finding.citation.page == 1 and len(finding.citation.quote) >= 10


def test_neighbour_check_reads_the_frozen_snapshot_not_live_rows():
    store, vocab, _, _ = confirmed([adj("plastics", "textiles")])
    row = store.list_rows(ZONE)[0]
    store.save_row(row.model_copy(update={"other_activity_id": "food"}), row.version)
    answer = neighbour_answer(store, vocab, [Neighbour(lot_id=5, activity_id="textiles")])
    assert answer.answer == "incompatible"
    assert neighbour_answer(store, vocab, [Neighbour(lot_id=5, activity_id="food")]).answer == "compatible"


def test_source_is_asked_once_for_the_lot_of_the_zone():
    store, vocab, _, _ = confirmed([adj("plastics", "textiles"), adj("plastics", "chemicals")])
    source = FakeSource([Neighbour(lot_id=5, activity_id="food")])
    checks.check_neighbours(store, vocab, FakeDirectory(), source, ZONE, 100, "plasturgie")
    assert source.calls == [(ZONE, 100)]
