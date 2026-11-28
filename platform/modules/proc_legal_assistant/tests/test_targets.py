from modules.proc_legal_assistant.parsing import TargetRef, parse
from modules.proc_legal_assistant.targets import Target, TargetProblem, resolve_target
from modules.proc_contracts.contract import TenderLot
from modules.proc_legal.contract import normalize_article_key


def lot(n, index=None, status="published", days=None, kind="works"):
    return TenderLot(id=f"{n}.{index}" if index else str(n), n=n, lot_index=index, status=status,
                     days_left_to_j120=days, kind=kind)


TENDERS = {
    11: [lot(11)],
    12: [lot(12, 1, days=40), lot(12, 2, days=10), lot(12, 3, status="signed", days=2)],
    13: [lot(13, 1, days=10), lot(13, 2, days=10)],
    14: [lot(14, 1, status="signed", days=5), lot(14, 2, status="unsuccessful", days=1)],
    15: [lot(15, 1), lot(15, 2, days=30)],
}
calls: list[int] = []


def get_tender(n):
    calls.append(n)
    return TENDERS.get(n, [])


def run(question, screen=None):
    return resolve_target(parse(question, normalize_article_key).targets, screen, get_tender)


def test_tender_reference_in_question():
    got = run("où en est l'AO 12 ?")
    assert isinstance(got, Target) and got.tender == 12
    assert got.lot.id == "12.2"  # open lot with the fewest days left; the signed lot is closed
    assert [x.id for x in got.lots] == ["12.1", "12.2", "12.3"]
    single = run("طلب العروض عدد 11")
    assert isinstance(single, Target) and single.lot.id == "11" and single.tender == 11


def test_lot_reference_in_question():
    got = run("lot 1 de l'AO 12")
    assert isinstance(got, Target) and got.lot.id == "12.1"
    got = run("AO 12.3")
    assert isinstance(got, Target) and got.lot.id == "12.3"
    got = run("القسط 2 من طلب العروض عدد 13")
    assert isinstance(got, Target) and got.lot.id == "13.2"


def test_ties_go_to_lowest_lot_index():
    got = run("AO 13")
    assert isinstance(got, Target) and got.lot.id == "13.1"


def test_unknown_days_sort_last_and_closed_lots_are_a_fallback():
    assert run("AO 15").lot.id == "15.2"
    assert run("AO 14").lot.id == "14.2"  # no open lot: fewest days left among all


def test_no_reference_gives_none():
    assert run("quelle procédure pour des travaux ?") is None
    assert resolve_target([], None, get_tender) is None


def test_unknown_tender_said_unknown():
    got = run("AO 99")
    assert got == TargetProblem(reason="target_unknown", ref="99")


def test_unknown_lot_said_unknown():
    assert run("AO 12.9") == TargetProblem(reason="target_unknown", ref="12.9")
    assert run("lot 1 de l'AO 11") == TargetProblem(reason="target_unknown", ref="11.1")  # single-lot tender


def test_two_references_ask():
    assert run("AO 12 et AO 13") == TargetProblem(reason="target_ambiguous")
    assert run("AO 12.1 et AO 12.2") == TargetProblem(reason="target_ambiguous")
    assert run("AO 12.2 lot 3") == TargetProblem(reason="target_ambiguous")


def test_two_references_do_not_look_anything_up():
    calls.clear()
    run("AO 12 et AO 13")
    assert calls == []


def test_screen_and_question_disagree_ask():
    assert run("AO 12", TargetRef(tender=13)) == TargetProblem(reason="target_ambiguous")
    assert run("lot 2", TargetRef(tender=12, lot=1)) == TargetProblem(reason="target_ambiguous")


def test_screen_fields_count_as_references():
    got = run("quelle procédure ?", TargetRef(tender=12, lot=1))
    assert isinstance(got, Target) and got.lot.id == "12.1"
    got = run("lot 2", TargetRef(tender=12))
    assert isinstance(got, Target) and got.lot.id == "12.2"
    got = run("AO 12", TargetRef(tender=12))
    assert isinstance(got, Target) and got.lot.id == "12.2"
    assert run("AO 99", TargetRef(tender=None)) == TargetProblem(reason="target_unknown", ref="99")


def test_lot_without_tender_asks():
    assert run("القسط 2") == TargetProblem(reason="target_incomplete", ref="lot 2")
    assert run("quelle procédure ?", TargetRef(lot=2)) == TargetProblem(reason="target_incomplete", ref="lot 2")
