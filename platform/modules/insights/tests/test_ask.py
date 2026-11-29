"""Ask the data: a question becomes a metric over the lots passed in, or no number."""
import ast
import logging
from pathlib import Path

import pytest

from modules.insights import ask, ask_catalogue, geo
from modules.insights.tests.dashboard_helpers import AS_OF, lot
from modules.proc_or import contract as proc_or
from modules.proc_or.contract import ORSettings

FR = "combien d'appels d'offres en retard à Sfax ?"
AR = "كم عدد طلبات العروض المتأخرة في صفاقس ؟"
OPEN = {"published", "opened", "under_evaluation", "evaluated", "at_commission", "approved_waiting_signature"}

# Late in Sfax: tenders 1 (two lots), 2 and 3 -> 3. Not counted: 4 (Tunis), 5 (signed), 6 (not expired),
# 7 (not launched, Sfax), 8 (zone only).
LOTS = [
    lot(1, "published", 1, opening=-130, governorate="صفاقس"),
    lot(1, "published", 2, opening=-130, governorate="ولاية صفاقس"),
    lot(2, "at_commission", opening=-200, governorate="Sfax"),
    lot(3, "opened", opening=-150, governorate="Sfax"),
    lot(4, "published", opening=-300, governorate="تونس"),
    lot(5, "signed", opening=-300, signature_date=-100, governorate="Sfax"),
    lot(6, "published", opening=-5, governorate="Sfax"),
    lot(7, "not_launched", governorate="Sfax"),
]
EXPECTED_LATE_SFAX = 3


def ask_(question, include_risk=True, lots=LOTS, **kw):
    return ask.answer(question, include_risk, AS_OF, lots=lots, **kw)


def direct_late_sfax(lots):
    return len({x.n for x in lots if x.status in OPEN and x.opening and x.j120 and AS_OF > x.j120.date()
                and geo.resolve_governorate(x.governorate) == 20})


def no_number(a):
    assert a.value is None and a.lots is None and a.forecast is None
    assert a.available_metrics


@pytest.mark.parametrize("question", [FR, AR])
def test_done_when_equals_direct_count(question):
    a = ask_(question, include_risk=False)
    assert direct_late_sfax(LOTS) == EXPECTED_LATE_SFAX
    assert (a.status, a.value, a.lots) == ("answered", EXPECTED_LATE_SFAX, 4)
    assert a.metric.id == "late_tenders" and a.metric.definition_fr == ask_catalogue.CATALOGUE[0].definition_fr
    assert a.metric.definition_ar and a.as_of == AS_OF
    assert a.filters.governorate.code == 20 and a.label


def test_known_governorate_without_lots_answers_zero():
    a = ask_("combien d'appels d'offres en retard à Tozeur ?")
    assert (a.status, a.value) == ("answered", 0)


def test_ma_as_first_word_is_answered():
    a = ask_("ما هو عدد طلبات العروض المتأخرة في صفاقس ؟")
    assert (a.status, a.value) == ("answered", EXPECTED_LATE_SFAX)


@pytest.mark.parametrize("question", [
    "combien de retards de paiement à Sfax ?",
    "كم عدد التأخيرات في الدفع في صفاقس ؟",
    "combien d'appels d'offres en retard à Paris ?",
    "كم عدد طلبات العروض المتأخرة في باريس ؟",
    "كم عدد طلبات العروض المتأخرة بباريس ؟",
    "combien de factures en retard à Sfax ?",
    "Quel montant total pour les appels d'offres en retard à Sfax ?",
])
def test_leftovers_get_the_list_and_no_number(question):
    a = ask_(question)
    assert a.status in {"unknown_place", "not_understood"}
    no_number(a)
    assert a.unknown_terms and len(a.governorates) == 24


@pytest.mark.parametrize("question", [
    "كم عدد طلبات العروض التي ما هي متأخرة في صفاقس؟",
    "كم عدد طلبات العروض المتأخرة التي ما هي في صفاقس؟",
    "combien d'appels d'offres en retard sauf à Sfax ?",
    "combien d'appels d'offres qui ne sont pas en retard à Sfax ?",
])
def test_negation_gives_no_number(question):
    a = ask_(question)
    assert a.status == "not_understood"
    no_number(a)
    assert a.unknown_terms


def test_out_of_scope_lists_metrics_for_reader():
    plain = ask_("combien à Sfax ?", include_risk=False)
    risk = ask_("combien à Sfax ?", include_risk=True)
    assert plain.status == risk.status == "out_of_scope"
    assert len(plain.available_metrics) == 3 and len(risk.available_metrics) == 5
    no_number(plain)


@pytest.mark.parametrize("question", [
    "combien de lots proches de J120 à Sfax ?", "prévision d'achèvement à Sfax ?"])
def test_risk_metric_restricted_for_non_risk_reader(monkeypatch, question):
    def boom(*a, **k):
        raise AssertionError("simulation must not run")

    monkeypatch.setattr(proc_or, "completion_forecast", boom)
    a = ask_(question, include_risk=False)
    assert a.status == "restricted"
    no_number(a)
    assert all(not x.risk for x in a.available_metrics)


def test_near_j120_answers_for_risk_reader():
    near = LOTS + [lot(9, "published", opening=-100, governorate="Sfax")]
    a = ask_("combien de lots proches de J120 à Sfax ?", lots=near)
    assert (a.status, a.value) == ("answered", 1)


def test_unsupported_filter():
    a = ask_("durée moyenne d'évaluation commission")
    assert a.status == "unsupported_filter" and a.value is None and a.candidates == ["step"]
    assert a.metric.id == "avg_evaluation_days"


def test_two_governorates_ambiguous():
    a = ask_("combien d'appels d'offres en retard à Sfax et Tunis ?")
    assert a.status == "ambiguous" and set(a.candidates) == {"Sfax", "Tunis"}
    no_number(a)


def test_place_matching_two_entries_ambiguous():
    lots = LOTS + [lot(10, "published", opening=-130, governorate="Tunis", zone="Sfax")]
    a = ask_(FR, lots=lots)
    assert a.status == "ambiguous" and len(a.candidates) == 2
    no_number(a)


def test_same_zone_name_two_governorates_is_ambiguous():
    lots = [
        lot(1, "published", opening=-130, governorate="Sfax", zone="حي النور"),
        lot(2, "published", opening=-130, governorate="Sfax", zone="حي النور"),
        lot(3, "published", opening=-130, governorate="Tunis", zone="حي النور"),
    ]
    alone = ask_("كم عدد طلبات العروض المتأخرة في حي النور ؟", lots=lots)
    assert alone.status == "ambiguous" and len(alone.candidates) == 2
    no_number(alone)
    named = ask_("كم عدد طلبات العروض المتأخرة في حي النور في صفاقس ؟", lots=lots)
    assert (named.status, named.value) == ("answered", 2)
    assert named.filters.zone.governorate.code == 20


@pytest.mark.parametrize("question", [
    "combien d'appels d'offres en retard à Zone Nord à Tunis ?",
    "كم عدد طلبات العروض المتأخرة في حي النور في تونس ؟",
])
def test_zone_in_another_governorate_than_named_gets_no_number(question):
    lots = LOTS + [lot(11, "published", opening=-130, governorate="Sfax", zone="Zone Nord"),
                   lot(12, "published", opening=-130, governorate="Sfax", zone="حي النور")]
    a = ask_(question, lots=lots)
    assert a.status == "ambiguous"
    assert {"Sfax", "Tunis"} <= set(a.candidates) and len(a.candidates) == 3
    no_number(a)


def test_forecast_answer_matches_oracle():
    settings = ORSettings(n_runs=20_000, seed=42, use_session_calendars=False, signature_delay_days=(3, 3))
    history = []
    for i, gap in enumerate((5, 25, 25, 25, 25)):
        history.append(lot(900 + i, "signed", zone="hist", governorate="H", tuneps_insertion=-300, opening=-290,
                           sent_for_evaluation=-280, evaluation_report=-270, commission_submission=-260,
                           board_date=-260 + gap, signature_date=-260 + gap + 4))
    steps = dict(tuneps_insertion=0, opening=0, sent_for_evaluation=0, evaluation_report=0, commission_submission=0)
    lots = history + [lot(1, "at_commission", governorate="Sfax", **steps)]
    a = ask_("prévision d'achèvement à Sfax", lots=lots, settings=settings)
    assert a.status == "answered" and a.value is None
    assert a.forecast.p50 == AS_OF.fromordinal(AS_OF.toordinal() + 28)
    assert a.forecast.label == a.label and a.forecast.forecast_lots == 1
    empty = ask_("prévision d'achèvement à Tunis", lots=lots, settings=settings)
    assert empty.status == "no_data" and empty.lots is None and empty.forecast is None
    assert empty.metric.id == "completion_forecast" and empty.filters.governorate.code == 1 and empty.as_of == AS_OF


def test_mean_with_no_case_is_no_data():
    a = ask_("durée moyenne d'évaluation à Sfax")
    assert a.status == "no_data" and a.value is None and a.lots is None and a.forecast is None
    assert a.metric.id == "avg_evaluation_days" and a.filters.governorate.code == 20 and a.as_of == AS_OF


def test_question_never_logged(caplog):
    caplog.set_level(logging.DEBUG)
    ask_("combien d'appels d'offres en retard à Zorglub ?")
    ask_(FR)
    assert "Zorglub" not in caplog.text and "retard" not in caplog.text


def test_ask_modules_import_no_model():
    root = Path(ask.__file__).parent
    for name in ("ask", "ask_parse", "ask_vocab", "ask_catalogue", "ask_metrics", "ask_text", "geo"):
        tree = ast.parse((root / f"{name}.py").read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = ([a.name for a in node.names] if isinstance(node, ast.Import)
                     else [node.module or ""] if isinstance(node, ast.ImportFrom) else [])
            assert not any(n.startswith(("modules.inference", "modules.agent")) for n in names), name


def test_too_many_metrics_hides_risk_ids_from_non_risk_reader():
    q = "combien d'appels d'offres en retard et de lots proches de J120 à Sfax ?"
    plain = ask_(q, include_risk=False)
    assert plain.status == "ambiguous" and "near_j120_lots" not in plain.candidates
    assert all(not x.risk for x in plain.available_metrics)
    risk = ask_(q, include_risk=True)
    assert {"late_tenders", "near_j120_lots"} <= set(risk.candidates)


@pytest.mark.parametrize("question", [
    "كم عدد طلبات العروض وما المتأخرة في صفاقس ؟",
    "كم عدد طلبات العروض المتأخرة بما في صفاقس ؟",
    "كم عدد طلبات العروض المتأخرة في صفاقس وما ؟",
    "combien d'appels d'offres pas en retard à Sfax ?",
])
def test_prefixed_ma_and_bare_pas_get_no_number(question):
    a = ask_(question)
    assert a.status != "answered"
    no_number(a)
