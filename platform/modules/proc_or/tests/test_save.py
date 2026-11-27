import time
from datetime import timedelta

import numpy as np
import pytest

from modules.proc_or.contract import ORSettings, SaveAction, Session
from modules.proc_or.risk import lot_risk
from modules.proc_or.save import (
    apply_actions, applicable_levers, clearly_below, make_action, risk_under, save_lot,
)
from modules.proc_or.simulate import Calendars
from modules.proc_or.tests.helpers import AS_OF, lot

# explicit calendars and durations (same shape as the 2026 data)
S = ORSettings(commission_sessions=[Session(date=AS_OF + timedelta(days=k), capacity=5) for k in (7, 21, 35)],
               board_sessions=[Session(date=AS_OF + timedelta(days=k), capacity=10) for k in (20, 48, 76)])
CAL = Calendars.from_settings(S, AS_OF)
SAMPLES = {"opening": np.array([30, 32, 35]), "sent_for_evaluation": np.array([3, 7, 9, 12]),
           "evaluation_report": np.array([15, 16, 20, 21, 26, 35, 36, 37, 41, 45, 51, 56, 79]),
           "commission_submission": np.array([8, 10, 22]), "board_date": np.array([13]),
           "signature_date": np.array([], dtype=np.int64)}


def run(t, threshold=0.5, s=S):
    return save_lot(t, AS_OF, s, SAMPLES, Calendars.from_settings(s, AS_OF), threshold, [])


def approved(n=10, j120=6):
    return lot(n, "approved_waiting_signature", j120=j120, opening=-115, sent_for_evaluation=-107,
               evaluation_report=-70, commission_submission=-70, board_date=-64)


def like_12(j120=23):
    return lot(12, "under_evaluation", j120=j120, opening=-98, sent_for_evaluation=-86)


# ---- levers and evaluation --------------------------------------------------------
def test_applicable_levers():
    assert applicable_levers(approved()) == ["sign_within"]
    assert applicable_levers(like_12()) == ["sign_within", "report_by", "commission_session", "board_session"]
    assert applicable_levers(like_12(), ORSettings(use_session_calendars=False)) == ["sign_within", "report_by"]


def test_apply_actions_is_pure_and_correct():
    t = like_12()
    acts = [make_action("report_by", AS_OF, 4), make_action("sign_within", AS_OF, 3),
            make_action("board_session", AS_OF, 14)]
    s2 = apply_actions(S, acts, t, AS_OF)
    assert s2.evaluation_max_days == 90                       # sent 86 days ago + 4
    assert s2.signature_delay_days == (3, 3)
    assert AS_OF + timedelta(days=14) in [x.date for x in s2.board_sessions]
    assert len(S.board_sessions) == 3 and S.evaluation_max_days is None   # input unchanged
    assert acts[0].description == "Obtenir le rapport d'évaluation au plus tard le 01/12/2026"


@pytest.mark.parametrize("action", [
    SaveAction(lever="report_by", on=AS_OF, description="x"),                 # not applicable: approved
    SaveAction(lever="board_session", on=AS_OF + timedelta(days=5), description="x"),
])
def test_apply_actions_rejects_levers_that_do_not_apply(action):
    with pytest.raises(ValueError):
        apply_actions(S, [action], approved(), AS_OF)


def test_apply_actions_rejects_short_notice_and_unresolved_calendars():
    with pytest.raises(ValueError, match="notice"):
        apply_actions(S, [make_action("board_session", AS_OF, 2)], like_12(), AS_OF)
    with pytest.raises(ValueError, match="resolve"):
        apply_actions(ORSettings(), [make_action("sign_within", AS_OF, 1)], like_12(), AS_OF)


def test_risk_under_matches_lot_risk():
    t = like_12()
    assert round(risk_under(t, S, AS_OF, SAMPLES, S.n_runs, CAL), 4) == lot_risk(t, AS_OF, S, SAMPLES, CAL).risk


def test_clearly_below():
    assert clearly_below(0.0, 0.5, 10_000) and clearly_below(0.43, 0.5, 10_000)
    assert not clearly_below(0.4986, 0.5, 10_000)    # below only by sampling luck
    assert not clearly_below(0.5, 0.5, 10_000)       # at the threshold: not saved


# ---- outcomes -----------------------------------------------------------------------
def test_already_safe_and_not_open():
    assert run(approved(j120=100)).status == "already_safe"
    gone = run(lot(9, "unsuccessful", opening=-120))
    assert gone.status == "not_open" and gone.options == []


def test_signature_only_lot_saved_by_signing_faster():
    res = run(approved())                                   # J120 in 6 days, only signature left
    assert res.status == "saved" and res.current_risk == pytest.approx(9 / 13, abs=0.015)
    assert all(o.effort == 1 and o.actions[0].lever == "sign_within" for o in res.options)
    days = [o.actions[0].days for o in res.options]
    assert days == sorted(days, reverse=True)               # least demanding first
    assert any(o.actions[0].days == 6 and o.risk == 0.0 for o in res.options)
    assert all(clearly_below(o.risk, 0.5, S.n_runs) for o in res.options)
    assert res.label == "simulé" and res.options[0].risk_display.endswith("(simulé)")


def test_tender_12_like_needs_two_levers():
    res = run(like_12())
    assert res.status == "saved" and res.current_risk > 0.95
    best = res.options[0]
    assert len(best.actions) <= 2 and {a.lever for a in best.actions} == {"sign_within", "report_by"}
    assert best.effort == 3 and best.risk < 0.01
    assert res.evaluated_scenarios > 0 and any("préavis" in a for a in res.assumptions)


def test_cannot_save_gives_best_attempt_and_alternatives():
    res = run(like_12(j120=2))                              # J120 in 2 days, sessions need 3 days' notice
    assert res.status == "cannot_save"
    assert res.alternatives and res.alternatives_kind == "recommendation" and res.alternatives_status == "to_confirm"
    assert all(o.risk >= 0.5 for o in res.options)


def test_expired_lot_is_not_searched():
    res = run(approved(j120=-1))
    assert res.status == "expired" and res.evaluated_scenarios == 0 and res.alternatives
    assert res.current_display == "100 % (constaté)"


def test_lower_threshold_asks_more():
    loose, strict = run(approved(), 0.5), run(approved(), 0.1)
    assert max(o.actions[0].days for o in strict.options) < max(o.actions[0].days for o in loose.options)


def test_deterministic_and_fast():
    t0 = time.perf_counter()
    first = run(like_12())
    assert time.perf_counter() - t0 < 3
    assert run(like_12()) == first


# ---- synthetic portfolio (as of 2026-11-27) --------------------------------------------
@pytest.fixture(scope="module")
def ctx():
    from modules.proc_or import service
    return service.build_context(ORSettings())


def test_synthetic_tender_106_saved_by_signature(ctx):
    from modules.proc_or import service
    # 106: board held at -3, J120 = -116 + 121 = +5, only the signature is left. Signature day =
    # max(board, today) + delay, so sign_within K counts from today here (the board is past) and the delay
    # becomes uniform on 3..min(15, K). The signature passes J120 (+5) only when the delay is above 5.
    # K = 5: delay 3..5, never late, risk 0 (the safe variant). K = 7: delay 3..7, late for 6 and 7 = 2 of 5
    # = 0.4, still clearly below 0.5 (the least demanding option). K = 8: 3 of 6 = 0.5, not saved.
    (res,) = service.save_tender(106, 0.5, ORSettings(), ctx)
    assert res.status == "saved"
    assert any(o.actions[0].lever == "sign_within" and o.actions[0].days == 5 and o.risk < 0.01
               for o in res.options)
    assert all(o.actions[0].lever == "sign_within" and o.effort == 1 for o in res.options)
    assert max(o.actions[0].days for o in res.options) == 7


def test_synthetic_expired_not_open_and_safe_tenders(ctx):
    from modules.proc_or import service
    # J120 passed and not signed: 108 (-124), 109 (-126), 110 (-127), 111 (-160); every lot is expired
    for n, lots in ((108, 1), (109, 1), (110, 1), (111, 2)):
        res = service.save_tender(n, 0.5, ORSettings(), ctx)
        assert [r.status for r in res] == ["expired"] * lots, n
    # closed lots: 101 not launched, 113 unsuccessful
    for n in (101, 113):
        assert [r.status for r in service.save_tender(n, 0.5, ORSettings(), ctx)] == ["not_open"]
    # current risk 0: 102 (J120 at +131), 103 (+101), 104 (+61), 114 (+51; board at +26 at the earliest, plus
    # at most 15 days of signature) and 117 (board at -2, latest signature +13, J120 +41)
    for n, lots in ((102, 1), (103, 1), (104, 3), (114, 1), (117, 1)):
        res = service.save_tender(n, 0.5, ORSettings(), ctx)
        assert [r.status for r in res] == ["already_safe"] * lots, n
    assert service.save_tender(999, 0.5, ORSettings(), ctx) == []


def test_synthetic_save_all(ctx):
    from modules.proc_or import service
    res = service.save_all(0.5, ORSettings(), ctx)
    by_id = {r.lot_id: r.status for r in res}
    # open lots at or above 0.5: the five past J120, 105 (J120 +30, board no earlier than +26: late for
    # delays above 4), 106, 107 (J120 today), 118 (J120 +26, board no earlier than +26)
    assert len(res) == 9 and sorted(by_id) == ["105", "106", "107", "108", "109", "110", "111.1", "111.2", "118"]
    assert {i for i, st in by_id.items() if st == "expired"} == {"108", "109", "110", "111.1", "111.2"}
    assert {i for i, st in by_id.items() if st == "saved"} == {"105", "106", "118"}
    # 107: J120 today and an extra session needs 3 days' notice, so nothing can be signed by today
    assert by_id["107"] == "cannot_save"


def test_threshold_validated():
    from modules.proc_or.contract import save_all, save_tender
    for bad in (0, -0.1, 1.5):
        with pytest.raises(ValueError):
            save_tender(1, bad)
        with pytest.raises(ValueError):
            save_all(bad)
