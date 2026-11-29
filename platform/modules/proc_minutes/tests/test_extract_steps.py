"""What the deterministic reader proposes from a sample transcript (« simulé »), with the boundaries: exact
(lot, step, date) tuples, a date equal to the session day, the day after, the day after today, an impossible date,
and two competing dates."""
from datetime import date

import pytest

from modules.proc_minutes import extract
from modules.proc_minutes.tests.minutes_helpers import HELD_ON, SAMPLE, TODAY, draft


def tuples(d):
    return [(p["lot_id"], p["step"], p["on"]) for p in d.fields["proposed_steps"]]


def one(line, lots=("12",), held_on=HELD_ON, today=TODAY):
    cues = extract.parse_cues(line)
    return [(f.lot_id, f.step, f.on) for f in extract.propose(cues, list(lots), held_on, today)]


def test_sample_gives_exactly_two_proposals(world):
    assert tuples(draft()) == [("12", "evaluation_report", "2026-11-25"), ("12", "opening", "2026-09-01")]


def test_next_session_date_is_not_proposed(world):
    assert all(p["on"] != "2026-12-15" for p in draft().fields["proposed_steps"])


def test_date_equal_to_the_session_day_is_accepted():
    assert one("Le rapport d'évaluation du lot 12 a été remis le 26 novembre 2026.") == [
        ("12", "evaluation_report", date(2026, 11, 26))]


def test_day_after_the_session_is_refused():
    assert one("Le rapport d'évaluation du lot 12 a été remis le 27 novembre 2026.") == []


def test_day_after_today_is_refused_even_before_a_later_session():
    assert one("Le rapport d'évaluation du lot 12 a été remis le 27/11/2026.", held_on=date(2026, 12, 1),
               today=date(2026, 11, 26)) == []
    assert one("Le rapport d'évaluation du lot 12 a été remis le 27/11/2026.", held_on=date(2026, 12, 1),
               today=date(2026, 11, 27)) == [("12", "evaluation_report", date(2026, 11, 27))]


@pytest.mark.parametrize("text", ["31/02/2026", "le 31 février 2026", "29/02/2026", "12/13/2026", "00/05/2026"])
def test_impossible_date_is_dropped_not_corrected(text):
    assert one(f"Le rapport d'évaluation du lot 12 a été remis le {text}.") == []


def test_two_competing_dates_in_one_cue_give_nothing():
    assert one("Rapport d'évaluation du lot 12 remis le 20/11/2026 puis le 24/11/2026.") == []


def test_two_readings_of_the_same_date_count_once():
    assert one("Rapport d'évaluation du lot 12 remis le 24/11/2026, soit le 24 novembre 2026.") == [
        ("12", "evaluation_report", date(2026, 11, 24))]


def test_same_step_twice_with_different_dates_gives_nothing():
    text = ("Rapport d'évaluation du lot 12 remis le 20/11/2026.\nRapport d'évaluation du lot 12 remis le 24/11/2026.")
    assert one(text) == []


def test_two_steps_in_one_cue_give_nothing():
    assert one("Après l'ouverture, le rapport d'évaluation du lot 12 est remis le 24/11/2026.") == []


def test_several_lots_need_a_lot_named_in_the_cue():
    line = "Le rapport d'évaluation est remis le 24/11/2026."
    assert one(line, lots=("12", "13")) == []
    assert one("Le rapport d'évaluation du lot 13 est remis le 24/11/2026.", lots=("12", "13")) == [
        ("13", "evaluation_report", date(2026, 11, 24))]
    assert one(line, lots=("12",)) == [("12", "evaluation_report", date(2026, 11, 24))]


def test_a_lot_outside_the_session_is_never_proposed():
    assert one("Le rapport d'évaluation du lot 99 est remis le 24/11/2026.", lots=("12", "13")) == []


def test_first_of_the_month_and_accents_are_read():
    assert one("Dossier complet du lot 12 reçu le 1er août 2026.") == [("12", "commission_file_complete",
                                                                        date(2026, 8, 1))]


def test_statements_are_quoted_with_their_time_and_never_classified(world):
    d = draft()
    assert d.fields["statements"] == [
        {"at": "00:02:30", "text": "La commission rend un avis favorable avec réserves sur le lot 12."}]
    assert all(set(s) == {"at", "text"} for s in d.fields["statements"])


def test_evidence_span_points_at_the_quoted_cue(world):
    for p in draft().fields["proposed_steps"]:
        a, b = p["evidence_span"]
        assert SAMPLE[a:b] == p["evidence"]
