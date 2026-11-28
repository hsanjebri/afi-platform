"""Execution analysis, progress versus time consumed (#159). Every expected figure is worked out by hand."""
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from modules.proc_execution import analysis, service
from modules.proc_execution.adapters.memory import MemoryDeliveryStore
from modules.proc_execution.contract import (
    SIGNIFICANT_MAX_GAP, WATCH_MAX_GAP, AnalysisInput, AnalysisRejected, ContractNotFound,
)
from modules.proc_rules.contract import Suspension

AS_OF = date(2026, 11, 27)


def run(progress, time=None, **kw):
    return analysis.analyse(AnalysisInput(physical_progress=Decimal(str(progress)),
                                          time_consumed=None if time is None else Decimal(str(time)), **kw))


def codes(a):
    return [r.code for r in a.recommendations]


@pytest.fixture(autouse=True)
def memory_store(monkeypatch):
    store = MemoryDeliveryStore()
    monkeypatch.setattr(service, "store", lambda: store)


# --- the jury question: « réalisé à 40 %, alors que 65 % du délai contractuel est écoulé » ------------------------
def test_jury_question():
    a = run(40, 65)
    assert (a.time_consumed, a.physical_progress, a.gap_points) == (Decimal("65.0"), Decimal("40.0"), Decimal("25.0"))
    assert a.progress_index == Decimal("0.62")                         # 40 ÷ 65 = 0.615…
    assert (a.projected_total_pct, a.projected_overrun_pct) == (Decimal("162.5"), Decimal("62.5"))
    assert (a.status, a.status_label, a.threshold_kind) == ("significant_delay", "retard significatif", "interne")
    assert "à valider par l'AFI" in a.threshold_note
    assert a.exposure.penalty is None and "plafonnée à 5 % du montant, montant non calculable" in a.exposure.message
    assert a.exposure.missing == ["montant du marché", "taux journalier de pénalité", "durée contractuelle"]
    assert codes(a) == ["recovery_schedule", "site_meeting", "check_suspensions"]
    assert all(r.label == "recommandation" for r in a.recommendations)
    assert a.label is None and a.time_source == "typed"


def test_jury_question_with_amount_rate_and_duration_is_capped():
    # 100 days × 65/40 = 162.5 days: 62 whole days of delay (rounded down); 100 000 × 1/1000 × 62 = 6 200 > 5 000
    a = run(40, 65, duration_days=100, amount_excl_vat=Decimal("100000"), daily_rate="1/1000")
    assert (a.projected_duration_days, a.projected_delay_days) == (Decimal("162.5"), 62)
    e = a.exposure
    assert (e.days, e.uncapped, e.cap, e.penalty, e.capped) == (62, Decimal("6200"), Decimal("5000"),
                                                               Decimal("5000"), True)
    assert e.missing == [] and "(plafonnée à 5 %)" in e.message


# --- the 5 % cap on the projected delay: just below, at, just above -----------------------------------------------
@pytest.mark.parametrize(("time", "days", "penalty", "capped"), [
    ("74.5", 49, Decimal("4900"), False),    # 100 × 74.5/50 − 100 = 49 days
    ("75", 50, Decimal("5000"), False),      # exactly the cap
    ("75.5", 51, Decimal("5000"), True),     # 5 100 capped to 5 000
])
def test_cap_boundaries_on_the_projected_delay(time, days, penalty, capped):
    a = run(50, time, duration_days=100, amount_excl_vat=Decimal("100000"), daily_rate="1/1000")
    assert (a.projected_delay_days, a.exposure.penalty, a.exposure.capped) == (days, penalty, capped)


def test_projected_delay_is_rounded_down():
    # 100 × 50/30 = 166.67 days: 66 days of delay, never 67
    assert run(30, 50, duration_days=100).projected_delay_days == 66


# --- internal status thresholds, compared on exact values ---------------------------------------------------------
@pytest.mark.parametrize(("progress", "time", "status"), [
    (65, 65, "on_track"),                 # progress = time
    (70, 65, "on_track"),
    (55, 65, "watch"),                    # gap exactly 10
    ("54.9", 65, "significant_delay"),    # gap 10.1
    (40, 65, "significant_delay"),        # gap exactly 25
    ("39.9", 65, "critical"),             # gap 25.1
    (40, "65.04", "critical"),            # gap 25.04 shows as 25.0 but is above 25
    (0, 5, "critical"),                   # no progress while time has run
])
def test_status_thresholds(progress, time, status):
    assert run(progress, time).status == status


def test_thresholds_are_named_constants():
    assert (WATCH_MAX_GAP, SIGNIFICANT_MAX_GAP) == (Decimal("10"), Decimal("25"))


# --- boundaries of #159 ------------------------------------------------------------------------------------------
def test_time_zero_gives_no_index_and_a_message():
    a = run(0, 0)
    assert a.progress_index is None and a.status == "on_track"
    assert "indice d'avancement n'est pas calculable" in a.messages[0]


def test_no_progress_with_time_gives_no_extrapolation_and_is_critical():
    a = run(0, 30, duration_days=100)
    assert (a.progress_index, a.projected_total_pct, a.projected_delay_days) == (Decimal("0.00"), None, None)
    assert a.status == "critical" and "pas d'extrapolation" in " ".join(a.messages)
    assert "formal_notice" in codes(a)


def test_time_100_with_progress_below_is_late():
    a = run(80, 100, duration_days=100)
    assert a.contractual_late and "contractual_late" in a.flags
    assert (a.days_past_end, a.projected_delay_days) == (None, 25)   # no dates; 100 × 100/80 − 100
    assert "formal_notice" in codes(a)
    assert not run(100, 100).contractual_late


@pytest.mark.parametrize(("progress", "time", "financial", "asks"), [
    ("-1", 50, None, "avancement physique"),
    ("100.1", 50, None, "avancement physique"),
    (50, "100.1", None, "délai contractuel"),
    (50, "-0.1", None, "délai contractuel"),
    (50, 50, "101", "payé"),
])
def test_values_outside_0_100_are_refused_with_a_question(progress, time, financial, asks):
    with pytest.raises(AnalysisRejected, match=asks) as err:
        run(progress, time, financial_progress=None if financial is None else Decimal(financial))
    assert "?" in str(err.value)


def test_no_time_and_no_dates_asks_for_them():
    with pytest.raises(AnalysisRejected, match=r"\?"):
        run(40)


# --- financial versus physical progress --------------------------------------------------------------------------
@pytest.mark.parametrize(("financial", "signal"), [
    ("45", "aligned"),            # +5 points: within the tolerance
    ("45.1", "over_payment"),
    ("35", "aligned"),            # −5 points
    ("34.9", "under_payment"),
])
def test_payment_signal_boundaries(financial, signal):
    a = run(40, 65, financial_progress=Decimal(financial))
    assert a.payment_signal == signal
    assert ("check_payments" in codes(a)) == (signal == "over_payment")


# --- time consumed from dates, with suspensions -----------------------------------------------------------------
def test_time_from_dates():
    a = run(40, start=date(2026, 1, 1), duration_days=200, as_of=date(2026, 5, 11))  # 130 days
    assert (a.time_source, a.time_consumed, a.contractual_end) == ("dates", Decimal("65.0"), date(2026, 7, 20))
    assert a.projected_end == date(2026, 11, 22)                      # 200 × 65/40 = 325 days


def test_validated_suspension_stops_the_clock_and_extends_the_end():
    s = Suspension(start=date(2026, 2, 1), end=date(2026, 2, 10), document="OS arrêt 1", validated_by="u1")
    a = run(40, start=date(2026, 1, 1), duration_days=200, as_of=date(2026, 5, 21), suspensions=[s])
    assert (a.suspended_days, a.time_consumed, a.contractual_end) == (10, Decimal("65.0"), date(2026, 7, 30))


def test_unvalidated_suspension_is_ignored_and_flagged():
    s = Suspension(start=date(2026, 2, 1), end=date(2026, 2, 10), document="OS arrêt 1")
    a = run(40, start=date(2026, 1, 1), duration_days=200, as_of=date(2026, 5, 11), suspensions=[s])
    assert (a.suspended_days, a.time_consumed) == (0, Decimal("65.0"))
    assert "suspension_ignored_no_validated_document" in a.flags


def test_dates_win_over_a_typed_time():
    a = run(40, 90, start=date(2026, 1, 1), duration_days=200, as_of=date(2026, 5, 11))
    assert a.time_consumed == Decimal("65.0") and "dates contractuelles" in a.messages[0]


def test_past_the_end_counts_days_from_the_contractual_end():
    a = run(80, start=date(2026, 1, 1), duration_days=100, as_of=date(2026, 4, 20))   # end 2026-04-11
    assert (a.contractual_late, a.days_past_end, a.time_consumed) == (True, 9, Decimal("109.0"))


# --- sample contracts (« simulé ») ---------------------------------------------------------------------------------
def test_sample_s05_by_hand():
    # start 2026-07-29, due 2027-01-31: 186 days, 121 run (65.05 %); 40 % done; paid nothing yet (December)
    a = analysis.analyse_contract("S-05", AS_OF)
    assert (a.contract_ref, a.label, a.time_source) == ("S-05", "simulé", "dates")
    assert (a.time_consumed, a.physical_progress, a.financial_progress) == (Decimal("65.1"), Decimal("40.0"),
                                                                           Decimal("0.0"))
    assert a.status == "critical"                         # gap 25.05 > 25
    assert a.projected_delay_days == 116                  # 186 × 121/186 ÷ 0.4 = 302.5 days
    assert (a.exposure.penalty, a.exposure.capped) == (Decimal("4750"), True)   # 5 % of 95 000
    assert "sample_data" in a.flags and a.payment_signal == "under_payment"


def test_sample_s06_counts_its_validated_suspension():
    # start 2026-05-15, due 2026-11-20 (189 days), 5 suspended days: end 2026-11-25, 191 days run on 2026-11-27
    a = analysis.analyse_contract("S-06", AS_OF)
    assert (a.suspended_days, a.contractual_end, a.days_past_end) == (5, date(2026, 11, 25), 2)
    assert (a.time_consumed, a.status, a.contractual_late) == (Decimal("101.1"), "watch", True)
    assert (a.projected_delay_days, a.exposure.penalty) == (18, Decimal("13680"))


def test_delivered_samples_match_the_penalty_lines():
    for ref in ("S-01", "S-02", "S-03"):
        a = analysis.analyse_contract(ref, AS_OF)
        line = service.penalty_line(ref, AS_OF)
        assert a.status == "on_track" and a.physical_progress == Decimal("100.0")
        assert (a.exposure.days, a.exposure.penalty) == (line.days_late, line.penalty), ref
        assert codes(a) == (["penalty_letter"] if line.days_late else ["close_out"]), ref


def test_unknown_contract():
    with pytest.raises(ContractNotFound):
        analysis.analyse_contract("S-99", AS_OF)


def test_no_model_in_the_analysis():
    source = Path(analysis.__file__).read_text(encoding="utf-8")
    assert "inference" not in source and "agent" not in source


@pytest.mark.parametrize("breaks", ["suspension_label", "suspension_days", "start_after_due"])
def test_sample_analysis_fields_are_checked(breaks):
    import yaml
    data = yaml.safe_load(service.SAMPLE_FILE.read_text(encoding="utf-8"))
    s06 = next(c for c in data["contracts"] if c["ref"] == "S-06")
    if breaks == "suspension_label":
        del s06["suspensions"][0]["label"]
    elif breaks == "suspension_days":
        s06["suspension_days"] = 4
    else:
        s06["start"] = s06["due"]
    with pytest.raises(service.SampleDataError):
        service.parse_sample(data)
