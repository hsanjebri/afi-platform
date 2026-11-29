"""Abnormally-low-offer check fed by the bids store (#279): one subject per lot, the offers are the stored offer
amounts, never the signed contract amount. Invented thresholds (estimate 100000 TND, ratio 0.80, limit 80000),
invented offer references and amounts."""
from modules.proc_contracts import notify
from modules.proc_contracts.adapters.fake_notifier import FakeNotifier
from modules.proc_contracts.service import sync_alerts
from modules.proc_contracts.tests.helpers import AS_OF
from modules.proc_contracts.tests.integrity_helpers import (  # noqa: F401
    LOW,
    LOW_PLAN,
    bid_on,
    cov,
    invented_thresholds,
    line,
    run,
    tender,
)

LINKS = [(7, 1)]


def low_alerts(result):
    return [a for a in result.alerts if a.milestone == "integrity_low_offer"]


def low(bids, lots=None, plan=LOW_PLAN):
    return run(lots=lots or [tender(7)], plan=plan, links=LINKS, bids=bids)[0]


def test_one_bid_below_ratio_raises_alert_on_that_bid():
    result = low([bid_on("7", 60000)])
    [alert] = low_alerts(result)
    assert (alert.lot_id, alert.lot_label) == ("7", "AO 7")
    assert alert.evidence.offer_source == "bids" and alert.evidence.estimate == "100000"
    assert (alert.evidence.threshold_value, alert.evidence.compared_value) == ("80000", "60000")
    assert "amount_basis_to_confirm" in alert.flags and "to_confirm" in alert.flags


def test_bid_exactly_at_the_ratio_gives_none():
    result = low([bid_on("7", 80000)])
    assert low_alerts(result) == [] and cov(result, LOW).evaluated == 1 and cov(result, LOW).signals == 0


def test_bid_one_millime_below_the_ratio_raises():
    result = low([bid_on("7", "79999.999")])
    [alert] = low_alerts(result)
    assert alert.evidence.compared_value == "79999.999"


def test_bids_without_amount_are_ignored():
    result = low([bid_on("7"), bid_on("7", 60000, ref="OFF-002")])
    [alert] = low_alerts(result)
    assert alert.evidence.compared_value == "60000"


def test_only_bids_without_amount_gives_no_offer_amount():
    result = low([bid_on("7"), bid_on("7", ref="OFF-002")])
    assert low_alerts(result) == []
    assert cov(result, LOW).not_evaluated == {"no_offer_amount": 1} and cov(result, LOW).evaluated == 0


def test_several_bids_below_ratio_report_count_and_lowest():
    result = low([bid_on("7", 70000, "OFF-001"), bid_on("7", 50000, "OFF-002"), bid_on("7", 90000, "OFF-003")])
    [alert] = low_alerts(result)
    assert alert.evidence.compared_value == "50000"
    assert "2 offre(s) sur 3" in alert.evidence.formula


def test_bid_below_ratio_raises_while_contract_amount_is_above_ratio():
    """No fallback on the signed amount: the signal comes from the bid alone."""
    result = low([bid_on("7", 60000)], lots=[tender(7, amount=95000)])
    [alert] = low_alerts(result)
    assert alert.evidence.compared_value == "60000" and alert.evidence.offer_source == "bids"


def test_signed_amount_below_ratio_without_bid_gives_no_signal():
    result = low([], lots=[tender(7, amount=10000)])
    assert low_alerts(result) == []
    assert cov(result, LOW).not_evaluated == {"no_offer_amount": 1}


def test_multi_lot_tender_is_not_evaluated_estimate_not_per_lot():
    lots = [tender(7, index=1), tender(7, index=2)]
    result = low([bid_on("7.1", 10000), bid_on("7.2", 10000, "OFF-002")], lots=lots)
    assert low_alerts(result) == []
    c = cov(result, LOW)
    assert c.not_evaluated == {"estimate_not_per_lot": 2} and (c.evaluated, c.signals) == (0, 0)


def test_telegram_text_from_a_bid_signal_carries_no_amount_or_bidder():
    _, repo = run(lots=[tender(7, obj="Invented object seven")], plan=LOW_PLAN, links=LINKS,
                  bids=[bid_on("7", 61234.5, "OFF-SECRET")])
    sync_alerts(AS_OF, repo)
    fake = FakeNotifier(roles=("procurement_officer", "director_general"))
    notify.notify_alerts(AS_OF, repo, fake, "https://rassed.example.test", sleep=lambda _s: None)
    assert fake.sent, "an integrity signal must have been sent, else the test is vacuous"
    assert any("offre anormalement basse" in text for _, text in fake.sent)
    for role, text in fake.sent:
        assert role == "director_general"
        for forbidden in ("61234", "100000", "80000", "OFF-SECRET", "Invented object seven"):
            assert forbidden not in text
