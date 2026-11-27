from datetime import date

import pytest

from modules.proc_or.contract import LotDelta, LotRisk, TenderRisk, format_risk
from modules.proc_or.display import result_label


@pytest.mark.parametrize("risk,text", [
    (None, "—"),
    (0.0, "< 1 % (simulé)"),
    (0.0099, "< 1 % (simulé)"),
    (0.01, "1 % (simulé)"),
    (0.015, "2 % (simulé)"),          # half-up, not banker's rounding
    (0.5, "50 % (simulé)"),
    (0.6932, "69 % (simulé)"),
    (0.99, "99 % (simulé)"),
    (0.9901, "> 99 % (simulé)"),
    (0.9911, "> 99 % (simulé)"),      # tender 12
    (1.0, "> 99 % (simulé)"),         # a simulation never proves certainty
])
def test_format_simulated_boundaries(risk, text):
    assert format_risk(risk, simulated=True) == text


def test_format_facts():
    assert format_risk(1.0, simulated=False) == "100 % (constaté)"
    assert format_risk(None, simulated=False) == "—"
    assert result_label(True) == "simulé" and result_label(False) == "constaté"


def lot_risk(risk, simulated, **kw):
    return LotRisk(lot_id="1", n=1, lot=None, status="under_evaluation", j120=date(2026, 12, 1),
                   days_left=4, risk=risk, simulated=simulated, current_step=None, elapsed_days=None,
                   label=result_label(simulated), **kw)


def test_lot_risk_display_is_serialized():
    body = lot_risk(0.9911, True).model_dump(mode="json")
    assert body["risk_display"] == "> 99 % (simulé)" and body["label"] == "simulé"
    assert lot_risk(1.0, False).model_dump()["risk_display"] == "100 % (constaté)"


def test_tender_display_prefers_the_fact_at_equal_risk():
    from modules.proc_or.contract import ORSettings, RunInfo
    run = RunInfo(as_of=date(2026, 11, 27), n_runs=1, seed=1, assumptions=[], data_anomalies=[],
                  observed_samples={}, settings=ORSettings())
    tr = TenderRisk(n=1, risk=1.0, lots=[lot_risk(1.0, True), lot_risk(1.0, False)], critical_paths=[], run=run)
    assert tr.risk_display == "100 % (constaté)"
    empty = TenderRisk(n=1, risk=None, lots=[], critical_paths=[], run=run)
    assert empty.risk_display == "—"


def test_delta_displays():
    d = LotDelta(lot_id="12", n=12, old_risk=0.9911, new_risk=0.4589, delta=-0.53, saved=True)
    assert (d.old_display, d.new_display) == ("> 99 % (simulé)", "46 % (simulé)")
    expired = LotDelta(lot_id="1", n=1, old_risk=1.0, new_risk=1.0, delta=0.0, saved=False,
                       old_simulated=False, new_simulated=False)
    assert expired.new_display == "100 % (constaté)"


def test_synthetic_labels():
    from modules.proc_or.contract import ORSettings, tender_risk
    t108, t118 = tender_risk(108, ORSettings()), tender_risk(118, ORSettings())
    # 108: opening -124, J120 = -3, passed and unsigned: a fact, 100 %.
    assert (t108.lots[0].label, t108.lots[0].risk_display) == ("constaté", "100 % (constaté)")
    # 118: simulated, every path signs after J120 (+26): a simulation never shows 100 %.
    assert (t118.lots[0].label, t118.risk_display) == ("simulé", "> 99 % (simulé)")
    assert t118.lots[0].risk_display == "> 99 % (simulé)"
    # 106: risk 10/13 = 76.9 %, simulated (J120 at +5, signature delay 3..15 from today): half-up rounding, 77 %.
    t106 = tender_risk(106, ORSettings())
    assert t106.lots[0].label == "simulé" and t106.lots[0].risk_display == "77 % (simulé)"
