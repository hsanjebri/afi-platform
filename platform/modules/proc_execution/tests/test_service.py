"""Penalties end to end on the labelled sample (#57, #58). Expected values are worked out by hand from
sample_contracts.yaml, as of 2026-11-27 (the suite's AS_OF)."""
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from modules.audit import contract as audit
from modules.proc_execution import service
from modules.proc_execution.adapters.memory import MemoryDeliveryStore
from modules.proc_execution.contract import ContractNotFound, DeliveryRejected, ExecutionContract

AS_OF = date(2026, 11, 27)
NOW = datetime(2026, 11, 27, 9, 0, tzinfo=UTC)


@pytest.fixture
def s():
    return MemoryDeliveryStore()


@pytest.fixture(autouse=True)
def trail(monkeypatch):
    written = []

    def record(event):
        audit.check_event(event)
        written.append(event)
        return event

    monkeypatch.setattr(audit, "record", record)
    return written


def contract(**over) -> ExecutionContract:
    data = dict(ref="T-1", tender_label="AO test", subject="test", amount_excl_vat=Decimal("100000"),
                daily_rate="1/1000", due=date(2026, 11, 1), delivered=None, suspension_days=0)
    data.update(over)
    return ExecutionContract(**data)


# expected by hand: (state, days late, penalty, capped)
EXPECTED = {
    "S-01": ("late_delivered", 20, Decimal("24000"), False),     # 1 200 000 × 1/1000 × 20; cap 60 000
    "S-02": ("on_time", 0, Decimal("0"), False),                 # delivered 5 days early
    "S-03": ("late_delivered", 66, Decimal("9000"), True),       # 180 000 × 1/400 × 66 = 29 700 > cap 9 000
    "S-04": ("late_ongoing", 27, Decimal("67500"), False),       # 2 500 000 × 1/1000 × 27; cap 125 000
    "S-05": ("in_progress", 0, Decimal("0"), False),             # due 2027-01-31
    "S-06": ("late_ongoing", 2, Decimal("1520"), False),         # 7 days − 5 suspension days; 760 000 × 2/1000
}


def test_sample_lines_match_the_hand_computation(s):
    lines = {x.contract.ref: x for x in service.penalty_lines(AS_OF, store=s)}
    assert set(lines) == set(EXPECTED)
    for ref, (state, days, penalty, capped) in EXPECTED.items():
        x = lines[ref]
        assert (x.state, x.days_late, x.penalty, x.capped) == (state, days, penalty, capped), ref
        assert x.label == "simulé" and "sample_data" in x.flags and x.contract.sample


def test_lines_are_sorted_most_exposed_first(s):
    assert [x.contract.ref for x in service.penalty_lines(AS_OF, store=s)] == [
        "S-04", "S-01", "S-03", "S-06", "S-02", "S-05"]


def test_exposure_totals(s):
    e = service.exposure(AS_OF, store=s)
    assert e.total == Decimal("102020") and e.contracts == 6
    assert (e.late_contracts, e.capped_contracts) == (4, 1)
    assert e.by_state == {"late_ongoing": Decimal("69020"), "late_delivered": Decimal("33000"),
                          "on_time": Decimal("0"), "in_progress": Decimal("0")}
    assert e.label == "simulé"
    # paid by hand: 1 080 000 + 350 000 + 174 000 + 1 500 000 + 0 (S-05 pays in December) + 228 000
    assert (e.paid, e.remaining_to_pay, e.beyond_remaining) == (Decimal("3332000"), Decimal("1753000"),
                                                                 Decimal("3000"))


# expected by hand: (paid, remaining to pay, penalty beyond the remaining payments)
PAYMENTS = {
    "S-01": (Decimal("1080000"), Decimal("120000"), Decimal("0")),
    "S-02": (Decimal("350000"), Decimal("0"), Decimal("0")),
    "S-03": (Decimal("174000"), Decimal("6000"), Decimal("3000")),     # penalty 9 000 > 6 000 left to pay
    "S-04": (Decimal("1500000"), Decimal("1000000"), Decimal("0")),
    "S-05": (Decimal("0"), Decimal("95000"), Decimal("0")),
    "S-06": (Decimal("228000"), Decimal("532000"), Decimal("0")),
}


def test_penalties_against_remaining_payments(s):
    lines = {x.contract.ref: x for x in service.penalty_lines(AS_OF, store=s)}
    for ref, expected in PAYMENTS.items():
        x = lines[ref]
        assert (x.paid, x.remaining_to_pay, x.beyond_remaining) == expected, ref
        assert ("penalty_exceeds_remaining_payments" in x.flags) == (expected[2] > 0), ref


@pytest.mark.parametrize(("paid", "beyond"), [
    (Decimal("94999"), Decimal("0")),      # 5 001 left: the 5 000 penalty fits
    (Decimal("95000"), Decimal("0")),      # exactly 5 000 left: fits, no flag
    (Decimal("95001"), Decimal("1")),      # 4 999 left: 1 TND beyond
    (Decimal("100000"), Decimal("5000")),  # fully paid: all of it beyond
])
def test_remaining_payment_boundaries(paid, beyond):
    from modules.proc_execution.contract import Payment
    c = contract(delivered=date(2026, 12, 21), payments=[Payment(paid_on=date(2026, 6, 1), amount_excl_vat=paid)])
    x = service.line_for(c, date(2026, 12, 31))
    assert (x.penalty, x.beyond_remaining) == (Decimal("5000"), beyond)
    assert ("penalty_exceeds_remaining_payments" in x.flags) == (beyond > 0)


def test_an_ongoing_delay_grows_until_delivery_is_recorded(s):
    later = {x.contract.ref: x for x in service.penalty_lines(date(2026, 12, 7), store=s)}
    assert later["S-04"].days_late == 37 and "still_running" in later["S-04"].flags
    assert later["S-01"].days_late == 20                         # delivered: frozen


@pytest.mark.parametrize(("delivered", "suspension", "days"), [
    (date(2026, 11, 1), 0, 0),      # on the due day: not late
    (date(2026, 11, 2), 0, 1),      # the day after: 1 day
    (date(2026, 10, 20), 0, 0),     # early: never negative
    (date(2026, 11, 4), 5, 0),      # suspensions longer than the delay: 0, not negative
    (date(2026, 11, 10), 5, 4),
])
def test_days_late_boundaries(delivered, suspension, days):
    assert service.line_for(contract(delivered=delivered, suspension_days=suspension), AS_OF).days_late == days


def test_cap_boundary_at_five_percent():
    # 100 000 × 1/1000 = 100 a day; the cap is 5 000, reached on day 50
    below = service.line_for(contract(delivered=date(2026, 12, 20)), date(2026, 12, 31))
    assert (below.days_late, below.penalty, below.cap, below.capped) == (49, Decimal("4900"), Decimal("5000"), False)
    at_cap = service.line_for(contract(delivered=date(2026, 12, 21)), date(2026, 12, 31))
    assert (at_cap.days_late, at_cap.penalty, at_cap.capped) == (50, Decimal("5000"), False)
    over = service.line_for(contract(delivered=date(2026, 12, 22)), date(2026, 12, 31))
    assert (over.days_late, over.uncapped, over.penalty, over.capped) == (51, Decimal("5100"), Decimal("5000"), True)
    assert "plafond 5 % = 5 000,000 TND" in over.formula


def test_record_delivery_overrides_the_sample_and_keeps_history(s, trail):
    service.record_delivery("S-04", date(2026, 11, 10), user_id="u1", user_name="Service technique",
                            confirmed=True, note="PV de réception", as_of=AS_OF, now=NOW, store=s)
    service.record_delivery("S-04", date(2026, 11, 12), user_id="u1", user_name="Service technique",
                            confirmed=True, as_of=AS_OF, now=NOW, store=s)
    x = service.penalty_line("S-04", AS_OF, store=s)
    assert (x.state, x.days_late, x.penalty) == ("late_delivered", 12, Decimal("30000"))
    assert x.contract.delivered_source == "recorded"
    assert [d.delivered for d in service.deliveries("S-04", store=s)] == [date(2026, 11, 10), date(2026, 11, 12)]
    assert [e.action for e in trail] == ["proc_execution.delivery_recorded"] * 2
    assert trail[0].validation.decision == "confirmed" and "PV de réception" not in trail[0].model_dump_json()


def test_record_delivery_rules(s):
    with pytest.raises(DeliveryRejected, match="confirmée"):
        service.record_delivery("S-04", date(2026, 11, 10), user_id="u", user_name="n", confirmed=False,
                                as_of=AS_OF, store=s)
    with pytest.raises(DeliveryRejected, match="futur"):
        service.record_delivery("S-04", date(2026, 11, 28), user_id="u", user_name="n", confirmed=True,
                                as_of=AS_OF, store=s)
    with pytest.raises(ContractNotFound):
        service.record_delivery("S-99", date(2026, 11, 10), user_id="u", user_name="n", confirmed=True,
                                as_of=AS_OF, store=s)
    with pytest.raises(DeliveryRejected, match="note"):
        service.record_delivery("S-04", date(2026, 11, 10), user_id="u", user_name="n", confirmed=True,
                                note="x" * 2001, as_of=AS_OF, store=s)
    assert service.deliveries("S-04", store=s) == []
    with pytest.raises(ContractNotFound):
        service.deliveries("S-99", store=s)


def test_penalty_letter_goes_to_the_trust_gate(s, monkeypatch):
    from modules.proc_drafts import contract as drafts
    captured = {}

    def create_draft(kind, target, title, fields, **kw):
        captured.update(kind=kind, target=target, title=title, fields=fields, **kw)
        return "draft"

    monkeypatch.setattr(drafts, "create_draft", create_draft)
    assert service.penalty_letter("S-03", created_by="u1", as_of=AS_OF, store=s) == "draft"
    f = captured["fields"]
    assert (captured["kind"], captured["target"], captured["created_by"]) == ("penalty_letter", "contract:S-03", "u1")
    assert (f["days_late"], f["penalty"], f["cap"], f["capped"], f["sample"]) == (66, "9000.000", "9000.000",
                                                                                   True, True)
    assert "(simulé)" in captured["title"]
    assert (f["paid"], f["remaining_to_pay"], f["beyond_remaining"]) == ("174000", "6000", "3000.000")
    assert "3 000,000 TND restent à recouvrer" in f["extra_paragraph"]
    assert captured["calculation"].output == {"penalty": "9000.000", "capped": True}


def test_penalty_letter_for_an_ongoing_delay_says_so_and_none_without_delay(s, monkeypatch):
    from modules.proc_drafts import contract as drafts
    seen = []
    monkeypatch.setattr(drafts, "create_draft", lambda *a, **k: seen.append(a[3]) or "d")
    service.penalty_letter("S-04", created_by="u1", as_of=AS_OF, store=s)
    assert "jusqu'au 27/11/2026" in seen[0]["extra_paragraph"] and seen[0]["delivered"] == "2026-11-27"
    assert "recouvrer" not in seen[0]["extra_paragraph"]  # 1 000 000 left to pay covers 67 500
    with pytest.raises(DeliveryRejected, match="Aucun retard"):
        service.penalty_letter("S-02", created_by="u1", as_of=AS_OF, store=s)
    with pytest.raises(ContractNotFound):
        service.penalty_letter("S-99", created_by="u1", as_of=AS_OF, store=s)


def test_health(s):
    h = service.health(store=s)
    assert (h.status, h.details["sample_contracts"]) == ("ok", 6)


# --- #57: the labelled sample ------------------------------------------------------------------------------------
def _raw():
    import yaml
    return yaml.safe_load(service.SAMPLE_FILE.read_text(encoding="utf-8"))


def test_every_sample_row_is_labelled_simulated():
    _, contracts = service._sample()
    assert contracts and all(c.label == "simulé" and c.sample for c in contracts)
    assert all(p.label == "simulé" for c in contracts for p in c.payments)
    assert sum(len(c.payments) for c in contracts) == 11


def test_sample_lives_outside_afi_data():
    assert "data" not in service.SAMPLE_FILE.parts


@pytest.mark.parametrize("breaks", ["contract_label", "payment_label", "order", "over_amount", "duplicate"])
def test_sample_rules_are_enforced(breaks):
    data = _raw()
    c = data["contracts"][0]
    if breaks == "contract_label":
        del c["label"]
    elif breaks == "payment_label":
        c["payments"][0]["label"] = "réel"
    elif breaks == "order":
        c["payments"].reverse()
    elif breaks == "over_amount":
        c["payments"].append({"paid_on": date(2026, 9, 1), "amount_excl_vat": 120001, "label": "simulé"})
    else:
        data["contracts"].append(dict(c))
    with pytest.raises(service.SampleDataError):
        service.parse_sample(data)


def test_payments_up_to_the_full_amount_are_accepted():
    data = _raw()
    data["contracts"][0]["payments"].append({"paid_on": date(2026, 9, 1), "amount_excl_vat": 120000,
                                            "label": "simulé"})
    assert service.parse_sample(data)[1][0].paid(AS_OF) == Decimal("1200000")


@pytest.mark.parametrize(("as_of", "paid"), [
    (date(2026, 3, 14), Decimal("0")),          # the day before the first payment
    (date(2026, 3, 15), Decimal("240000")),     # a payment counts on its own day
    (AS_OF, Decimal("1080000")),
])
def test_paid_counts_payments_up_to_as_of(as_of, paid):
    s01 = next(c for c in service._sample()[1] if c.ref == "S-01")
    assert s01.paid(as_of) == paid


def test_a_future_payment_is_not_counted_yet():
    s05 = next(c for c in service._sample()[1] if c.ref == "S-05")
    assert (s05.paid(AS_OF), s05.paid(date(2026, 12, 15))) == (Decimal("0"), Decimal("28500"))
