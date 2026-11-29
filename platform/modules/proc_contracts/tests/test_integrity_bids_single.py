"""Single-offer check fed by the bids store (#279): the count is the number of stored offers of the lot. A lot
with no stored offer stays unknown, never zero. Invented lots and offer references only."""
import json

from modules.proc_contracts.tests.integrity_helpers import (  # noqa: F401
    SINGLE,
    bid_on,
    cov,
    invented_thresholds,
    run,
    tender,
)


def single_alerts(result):
    return [a for a in result.alerts if a.milestone == "integrity_single_offer"]


def test_open_lot_without_bids_stays_offer_count_unknown():
    result, _ = run(lots=[tender(1, "opened")])
    assert single_alerts(result) == []
    assert cov(result, SINGLE).not_evaluated == {"offer_count_unknown": 1} and cov(result, SINGLE).evaluated == 0


def test_open_lot_with_one_bid_raises_single_offer():
    result, _ = run(lots=[tender(1, "opened")], bids=[bid_on("1")])
    [alert] = single_alerts(result)
    assert (alert.lot_id, alert.n) == ("1", 1)
    assert (alert.evidence.threshold_value, alert.evidence.compared_value) == ("1", "1")
    c = cov(result, SINGLE)
    assert (c.evaluated, c.signals, c.not_evaluated) == (1, 1, {})


def test_open_lot_with_two_bids_gives_no_signal():
    result, _ = run(lots=[tender(1, "opened")], bids=[bid_on("1", ref="OFF-001"), bid_on("1", ref="OFF-002")])
    assert single_alerts(result) == []
    c = cov(result, SINGLE)
    assert (c.evaluated, c.signals) == (1, 0)


def test_bids_are_counted_per_lot_not_per_tender():
    lots = [tender(2, "opened", index=1), tender(2, "opened", index=2)]
    result, _ = run(lots=lots, bids=[bid_on("2.1", ref="OFF-001"), bid_on("2.1", ref="OFF-002"), bid_on("2.2")])
    assert [a.lot_id for a in single_alerts(result)] == ["2.2"]


def test_non_competitive_lot_with_one_bid_gives_no_signal():
    lots = [tender(1, "opened").model_copy(update={"nature": "direct"})]
    result, _ = run(lots=lots, bids=[bid_on("1")])
    assert single_alerts(result) == []
    assert cov(result, SINGLE).signals == 0


def test_single_offer_alert_flags_offer_count_to_confirm_and_carries_no_identity():
    result, _ = run(lots=[tender(1, "opened", obj="Invented object one")],
                    bids=[bid_on("1", 12345.678, ref="OFF-SECRET")])
    [alert] = single_alerts(result)
    assert "offer_count_to_confirm" in alert.flags and "to_confirm" in alert.flags
    dumped = json.dumps(result.model_dump(mode="json"), ensure_ascii=False)
    for forbidden in ("OFF-SECRET", "12345", "Invented object one", "Invented Awardee"):
        assert forbidden not in dumped
