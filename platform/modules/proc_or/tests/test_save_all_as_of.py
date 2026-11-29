"""`save_all` reads the facts at the date it is given, never at the server's own date (#280).

The same portfolio answers differently on either side of J120; the default is the platform's facts date
(Africa/Tunis, `AS_OF` when pinned), not `date.today()`.
"""
from datetime import date, datetime, timedelta

from modules.proc_contracts.contract import TenderLot
from modules.proc_or import service
from modules.proc_or.contract import ORSettings

BASE = date(2030, 1, 1)
S = ORSettings(n_runs=2_000)


def dm(day: date) -> datetime:
    return datetime.combine(day, datetime.min.time())


def lot(n: int, j120: date, opening_offset: int = -66, sent_offset: int = -55) -> TenderLot:
    """An open lot under evaluation, its step dates fixed in absolute time around `BASE`."""
    return TenderLot(id=str(n), n=n, status="under_evaluation", j120=dm(j120),
                     opening=dm(BASE + timedelta(days=opening_offset)),
                     sent_for_evaluation=dm(BASE + timedelta(days=sent_offset)))


def ctx(portfolio, as_of):
    return service.build_context(S, lots=portfolio, plan=[], as_of=as_of)


def test_as_of_changes_risk_and_sessions():
    portfolio = [lot(901, BASE + timedelta(days=45))]
    early = ctx(portfolio, BASE)
    late = ctx(portfolio, BASE + timedelta(days=20))
    assert service.open_lot_risks(S, early)[0][0].risk == 0.0
    assert service.open_lot_risks(S, late)[0][0].risk == 1.0
    assert service.save_all(0.5, S, early) == []
    assert [x.status for x in service.save_all(0.5, S, late)] == ["saved"]
    # the default calendars follow the date too: a session is first offered seven days later
    assert early.settings.commission_sessions[0].date == BASE + timedelta(days=7)
    assert late.settings.commission_sessions[0].date == BASE + timedelta(days=27)


def test_default_uses_facts_date_not_server_date(monkeypatch):
    from kernel import clock
    monkeypatch.setattr(clock, "facts_date", lambda: date(2031, 3, 4))
    built = service.build_context(S, lots=[], plan=[])
    assert built.as_of == date(2031, 3, 4)


def test_as_of_boundary_expiry_day_j120():
    j120 = BASE + timedelta(days=10)
    portfolio = [lot(902, j120)]
    statuses = {}
    for offset in (-1, 0, 1):
        as_of = j120 + timedelta(days=offset)
        risk = service.open_lot_risks(S, ctx(portfolio, as_of))[0][0]
        statuses[offset] = (risk.days_left, "expired" in risk.flags,
                            [x.status for x in service.save_all(0.5, S, ctx(portfolio, as_of))])
    assert statuses[-1] == (1, False, ["cannot_save"])   # the day before J120: not expired yet
    assert statuses[0] == (0, False, ["cannot_save"])    # J120 itself: still not expired
    assert statuses[1] == (-1, True, ["expired"])        # the day after: expired


def test_contract_save_all_takes_the_date(monkeypatch):
    """The public entry point forwards `as_of`: the same lot is not at risk early, saved late."""
    from modules.proc_or import contract
    monkeypatch.setattr(service.contracts, "list_tenders", lambda: [lot(903, BASE + timedelta(days=45))])
    monkeypatch.setattr(service.contracts, "list_plan", lambda: [])
    assert contract.save_all(0.5, S, as_of=BASE) == []
    assert [x.status for x in contract.save_all(0.5, S, as_of=BASE + timedelta(days=20))] == ["saved"]
